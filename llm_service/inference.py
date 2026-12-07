
import torch
from pathlib import Path
from transformers import (
    AutoTokenizer,
    AutoModelForCausalLM,
    BitsAndBytesConfig
)
from peft import PeftModel


# 1. Configuration
MODEL_ID = "Qwen/Qwen2.5-1.5B-Instruct"

ADAPTER_PATH = Path(__file__).resolve().parent / "model_adapter"


# 2. Service LLM
class SmartCampusLLM:

    def __init__(self):

        self.model = None
        self.tokenizer = None

    def load_model(self):

        if self.model is not None:
            return

        if not torch.cuda.is_available():
            raise RuntimeError("CUDA GPU is required for NF4 mode.")

        print("Loading SmartCampus QLoRA...")

        config = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.float16,
            bnb_4bit_use_double_quant=True
        )

        self.tokenizer = AutoTokenizer.from_pretrained(
            ADAPTER_PATH
        )

        base_model = AutoModelForCausalLM.from_pretrained(
            MODEL_ID,
            quantization_config=config,
            device_map={"": 0}
        )

        self.model = PeftModel.from_pretrained(
            base_model,
            ADAPTER_PATH,
            is_trainable=False
        )

        self.model.eval()

        print("SmartCampus QLoRA loaded successfully.")

    @torch.inference_mode()
    def generate(self, question, context=""):

        self.load_model()

        system_prompt = """
You are SmartCampus AI, an academic assistant.

Answer in the same language as the user:
French, English or Tunisian Arabizi.

Use the provided context when available.
Do not invent institutional information.
If information is missing, say so clearly.
"""

        user_prompt = question

        if context:
            user_prompt = (
                f"Context:\n{context}\n\n"
                f"Question:\n{question}"
            )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ]

        prompt = self.tokenizer.apply_chat_template(
            messages,
            tokenize=False,
            add_generation_prompt=True
        )

        inputs = self.tokenizer(
            prompt,
            return_tensors="pt"
        ).to(self.model.device)

        outputs = self.model.generate(
            **inputs,
            max_new_tokens=96,
            do_sample=False,
            repetition_penalty=1.1,
            pad_token_id=self.tokenizer.eos_token_id
        )

        generated_tokens = outputs[
            0, inputs["input_ids"].shape[1]:
        ]

        response = self.tokenizer.decode(
            generated_tokens,
            skip_special_tokens=True
        )

        return response.strip()


# Shared instance
llm = SmartCampusLLM()
