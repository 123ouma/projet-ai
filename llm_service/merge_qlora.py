import os
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ["HF_HUB_OFFLINE"] = "1"

import torch
import psutil

from huggingface_hub import try_to_load_from_cache
from transformers import AutoModelForCausalLM, AutoTokenizer
from peft import PeftModel

MODEL_ID = "Qwen/Qwen2.5-1.5B-Instruct"

ADAPTER_PATH = Path(
    r"D:\SmartCampus-LLM\outputs\arabizi_qlora_v2_128\best_adapter"
)

OUTPUT_PATH = Path(
    r"D:\SmartCampus-LLM\ollama_export\merged_model"
)

# Verification de la RAM
available_ram = psutil.virtual_memory().available / 1024**3

print(f"RAM disponible : {available_ram:.2f} Gio")

if available_ram < 7:
    raise RuntimeError(
        "Liberez au moins 7 Gio de RAM avant la fusion."
    )

# Recuperation du modele deja telecharge
cached_weights = try_to_load_from_cache(
    MODEL_ID, "model.safetensors"
)

if not isinstance(cached_weights, str):
    raise RuntimeError("Modele de base absent du cache.")

BASE_PATH = Path(cached_weights).parent

print("1. Chargement du modele de base sur CPU...")

base_model = AutoModelForCausalLM.from_pretrained(
    BASE_PATH,
    dtype=torch.float16,
    device_map={"": "cpu"},
    low_cpu_mem_usage=True,
    local_files_only=True
)

print("2. Chargement de notre adaptateur QLoRA...")

model = PeftModel.from_pretrained(
    base_model,
    ADAPTER_PATH,
    is_trainable=False,
    local_files_only=True
)

print("3. Fusion des poids...")

with torch.no_grad():
    merged_model = model.merge_and_unload(
        safe_merge=True
    )

print("4. Sauvegarde du modele fusionne...")

OUTPUT_PATH.mkdir(parents=True, exist_ok=True)

merged_model.save_pretrained(
    OUTPUT_PATH,
    safe_serialization=True
)

tokenizer = AutoTokenizer.from_pretrained(
    ADAPTER_PATH,
    local_files_only=True
)

tokenizer.save_pretrained(OUTPUT_PATH)

print("SUCCESS : Fusion terminee.")
print(f"Modele disponible : {OUTPUT_PATH}")& "D:\SmartCampus-LLM\.venv\Scripts\python.exe" 