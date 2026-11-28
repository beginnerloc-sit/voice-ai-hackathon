# The proactive gate: our fine-tuned listener "forms, 512 tokens" (version 14) plus the wake-up rule.
#
# How it listens (the same as in the notebooks):
#   - the conversation is cut into steps of 16 Qwen tokens; a step is also scored at the end of every sentence
#   - at each step the model reads the latest 512 tokens and each responsibility, and gives a probability
#   - it wakes up when the probability RISES above its recent average by more than the threshold ("rise" rule),
#     the probability itself is at least the minimum, and it has not woken for that responsibility in the last
#     few steps ("quiet steps")

import os
import time
import numpy
import torch
from transformers import AutoTokenizer, AutoModelForSequenceClassification

BACKEND_FOLDER = os.path.dirname(os.path.abspath(__file__))
PROJECT_FOLDER = os.path.dirname(BACKEND_FOLDER)
DEFAULT_MODEL_FOLDER = os.path.join(PROJECT_FOLDER, "models", "fine_tuned_nli_v14_forms_512_weights32")
LISTENER_TOKENIZER_NAME = "MoritzLaurer/deberta-v3-base-zeroshot-v2.0"   # the model's own tokenizer (not saved with it)
STEP_TOKENIZER_NAME = "Qwen/Qwen2.5-1.5B-Instruct"                     # the steps were counted with this tokenizer

STEP_TOKENS = 16              # one step = 16 Qwen tokens, about 5 seconds of speech
WINDOW_TOKENS = 512           # forms_512 reads the latest 512 tokens
MAXIMUM_PAIR_TOKENS = 512     # window + responsibility; the oldest words are dropped if it does not fit
CHANGE_WINDOW = 3             # "rise" = probability now minus the average of the previous 3 steps
CONTEXT_TOKENS_FOR_ANSWER = 600

DEFAULT_SETTINGS = {
    "threshold": 0.08,             # the rise needed to wake up (version 8's live value for B; tune it with the slider)
    "minimum_probability": 0.5,    # the model must also be at least this sure
    "quiet_steps": 3,              # no second wake-up for the same responsibility within this many steps
    "baseline_mode": 0,            # 0 = rise over the average of the last 3 steps; 1 = rise over the LOWEST of the last 8 steps
    "winner_share": 0,             # 0 = every responsibility may wake; 1 = only the biggest riser of the step may wake;
                                   # 0.7 = a responsibility may wake only if its rise is at least 70 % of the biggest rise
}
SLOW_BASELINE_STEPS = 8


def choose_device():
    requested = os.environ.get("LISTENER_DEVICE", "").strip()
    if requested != "":
        return requested
    if torch.cuda.is_available():
        return "cuda"
    return "cpu"


class ListenerModel:
    # Loaded once, shared by every session.
    def __init__(self):
        self.model_folder = os.environ.get("LISTENER_MODEL_FOLDER", DEFAULT_MODEL_FOLDER)
        if not os.path.exists(os.path.join(self.model_folder, "config.json")):
            raise FileNotFoundError(
                "The trained model is not in " + self.model_folder + ". Copy the folder "
                "fine_tuned_nli_v14_forms_512_weights32 from Google Drive (MyDrive/always_listening_project) into the "
                "models folder, or set LISTENER_MODEL_FOLDER in backend/.env.")
        self.tokenizer = AutoTokenizer.from_pretrained(LISTENER_TOKENIZER_NAME)
        self.tokenizer.truncation_side = "left"       # cut the oldest words, never the latest ones
        self.step_tokenizer = AutoTokenizer.from_pretrained(STEP_TOKENIZER_NAME)
        self.model = AutoModelForSequenceClassification.from_pretrained(self.model_folder, dtype=torch.float32)
        self.model.eval()
        self.entailment_index = None
        for label in self.model.config.label2id:
            if str(label).lower() == "entailment":
                self.entailment_index = int(self.model.config.label2id[label])
        self.other_indices = []
        for index in range(self.model.config.num_labels):
            if index != self.entailment_index:
                self.other_indices.append(index)
        self.device = choose_device()
        self.model.to(self.device)
        self.use_bfloat16 = self.device == "cuda" and torch.cuda.is_bf16_supported()
        self.device_name = self.device
        if self.device == "cuda":
            self.device_name = torch.cuda.get_device_name(0)
        # Warm up, so the first real check is not slow.
        for repeat in range(3):
            self.probabilities("A quick check that the model runs.", ["Notify me whenever someone says hello."])

    def probabilities(self, recent_text, responsibilities):
        premises = []
        for responsibility in responsibilities:
            premises.append(recent_text)
        inputs = self.tokenizer(premises, responsibilities, truncation="only_first", max_length=MAXIMUM_PAIR_TOKENS,
                                padding=True, return_tensors="pt").to(self.device)
        with torch.no_grad():
            with torch.autocast(device_type="cuda", dtype=torch.bfloat16, enabled=self.use_bfloat16):
                logits = self.model(**inputs).logits
        logits = logits.float()
        if len(self.other_indices) == 1:
            scores = logits[:, self.entailment_index] - logits[:, self.other_indices[0]]
        else:
            scores = logits[:, self.entailment_index] - torch.logsumexp(logits[:, self.other_indices], dim=1)
        return torch.sigmoid(scores).cpu().numpy().tolist()


def rise_score(history, baseline_mode=0):
    if len(history) <= CHANGE_WINDOW:
        # Start-up: no earlier steps to compare with yet (e.g. a run that starts mid-meeting), so the rise is
        # measured from 0. The probability floor still applies, so this only wakes on a confident first line.
        return float(history[-1])
    if int(baseline_mode) == 1:
        baseline = float(min(history[-SLOW_BASELINE_STEPS - 1:-1]))     # slow baseline: lowest of the last 8 steps
    else:
        baseline = float(numpy.mean(history[-CHANGE_WINDOW - 1:-1]))   # average of the last 3 steps
    return max(0.0, history[-1] - baseline)


class Gate:
    # One conversation.
    def __init__(self, listener_model, responsibilities, settings):
        self.listener_model = listener_model
        self.responsibilities = list(responsibilities)
        self.settings = dict(settings)
        self.token_ids = []
        self.last_scored_end = 0
        self.steps_done = 0
        self.history = []
        self.last_wake_step = []
        for position in range(len(self.responsibilities)):
            self.history.append([])
            self.last_wake_step.append(-1000000)

    def score_step(self, step_end):
        window_start = max(0, step_end - WINDOW_TOKENS)
        recent_text = self.listener_model.step_tokenizer.decode(self.token_ids[window_start:step_end])
        started = time.time()
        if len(self.responsibilities) > 0:
            probabilities = self.listener_model.probabilities(recent_text, self.responsibilities)
        else:
            probabilities = []
        gate_ms = (time.time() - started) * 1000
        rises = []
        wakes = []
        baseline_mode = self.settings.get("baseline_mode", 0)
        for position in range(len(self.responsibilities)):
            self.history[position].append(probabilities[position])
            rises.append(rise_score(self.history[position], baseline_mode))
        # "Biggest riser": a strong line lifts every responsibility a little; only the one that rose most
        # (or close to it) may wake.
        winner_share = float(self.settings.get("winner_share", 0))
        biggest_rise = max(rises) if len(rises) > 0 else 0.0
        for position in range(len(self.responsibilities)):
            probability = probabilities[position]
            rise = rises[position]
            close_to_biggest = winner_share <= 0 or rise >= winner_share * biggest_rise
            quiet_enough = self.steps_done - self.last_wake_step[position] > self.settings["quiet_steps"]
            if (rise >= self.settings["threshold"] and probability >= self.settings["minimum_probability"]
                    and quiet_enough and close_to_biggest):
                wakes.append({"responsibility_index": position, "responsibility": self.responsibilities[position],
                              "probability": probability, "rise": rise, "step": self.steps_done, "token_end": step_end,
                              "heard": recent_text[-400:]})
                self.last_wake_step[position] = self.steps_done
        result = {"step": self.steps_done, "probabilities": probabilities, "rises": rises, "wakes": wakes,
                  "gate_ms": gate_ms, "window_tokens": step_end - window_start}
        self.steps_done = self.steps_done + 1
        self.last_scored_end = step_end
        return result

    def add_utterance(self, text):
        # Scores every full 16-token step, then the end of the sentence. Returns one result per scored step.
        new_ids = self.listener_model.step_tokenizer(" " + text.strip(), add_special_tokens=False)["input_ids"]
        for token_id in new_ids:
            self.token_ids.append(token_id)
        results = []
        while len(self.token_ids) - self.last_scored_end >= STEP_TOKENS:
            results.append(self.score_step(self.last_scored_end + STEP_TOKENS))
        if len(self.token_ids) > self.last_scored_end:
            results.append(self.score_step(len(self.token_ids)))
        return results

    def context_for_answer(self, wake_token_end):
        # The lines the gate reacted to (and anything said since), plus some earlier conversation as background.
        new_start = max(0, wake_token_end - 4 * STEP_TOKENS)
        earlier_start = max(0, new_start - CONTEXT_TOKENS_FOR_ANSWER)
        decode = self.listener_model.step_tokenizer.decode
        return decode(self.token_ids[earlier_start:new_start]), decode(self.token_ids[new_start:len(self.token_ids)])
