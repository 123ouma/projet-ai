"""SmartCampus pilot DPO, TRL 0.24.0, one NF4 base with two SFT adapters.
Smoke run is isolated; full run starts again from original SFT, not smoke.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import time
from collections import Counter

ROOT = Path(r'D:\SmartCampus-LLM')
os.environ.setdefault('HF_HOME', str(ROOT / 'huggingface'))
os.environ.setdefault('TOKENIZERS_PARALLELISM', 'false')

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read_rows(path, split):
    rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
    if len(rows) != {'train': 210, 'validation': 30}[split]:
        raise ValueError(f'Unexpected {split} count: {len(rows)}')
    if len({r['id'] for r in rows}) != len(rows) or any(r['split'] != split for r in rows):
        raise ValueError('Duplicate IDs or split mismatch')
    for r in rows:
        if r['chosen'] == r['rejected']:
            raise ValueError(f'Identical pair: {r["id"]}')
        if not r['prompt'] or r['prompt'][-1]['role'] != 'user':
            raise ValueError(f'Invalid prompt: {r["id"]}')
        for k in ('chosen', 'rejected'):
            if len(r[k]) != 1 or r[k][0]['role'] != 'assistant' or not r[k][0]['content'].strip():
                raise ValueError(f'Invalid completion: {r["id"]}/{k}')
    return rows

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-dir', type=Path, default=ROOT/'dpo_pilot_reviewed')
    p.add_argument('--adapter', type=Path, default=ROOT/'outputs'/'arabizi_qlora_v2_128'/'best_adapter')
    p.add_argument('--output', required=True, type=Path)
    p.add_argument('--smoke', action='store_true')
    a = p.parse_args()
    import torch, trl, transformers, peft, datasets, accelerate, bitsandbytes
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, set_seed
    from peft import PeftModel, prepare_model_for_kbit_training
    from trl import DPOTrainer, DPOConfig
    from datasets import Dataset
    if trl.__version__ != '0.24.0':
        raise RuntimeError('Requires TRL 0.24.0 as tested by import on the user PC')
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA is required for this local NF4 pilot')
    if a.output.exists():
        raise FileExistsError(f'Choose a new output directory: {a.output}')
    manifest = json.loads((a.data_dir/'review_manifest.json').read_text(encoding='utf-8'))
    for name in ('train.jsonl','validation.jsonl','test.jsonl'):
        if digest(a.data_dir/name) != manifest['sha256'][name]:
            raise ValueError(f'Dataset fingerprint mismatch: {name}')
    train = read_rows(a.data_dir/'train.jsonl', 'train')
    val = read_rows(a.data_dir/'validation.jsonl', 'validation')
    if {r['group'] for r in train} & {r['group'] for r in val}:
        raise ValueError('Group leakage')
    config = json.loads((a.adapter/'adapter_config.json').read_text(encoding='utf-8'))
    base_id = config['base_model_name_or_path']
    if base_id != 'Qwen/Qwen2.5-1.5B-Instruct':
        raise ValueError(f'Unexpected base model {base_id}')
    adapter_sha = digest(a.adapter/'adapter_model.safetensors')
    set_seed(42)
    tokenizer = AutoTokenizer.from_pretrained(str(a.adapter), local_files_only=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    def lengths(r):
        prompt = tokenizer.apply_chat_template(r['prompt'], tokenize=True, add_generation_prompt=True)
        plen = len(prompt)
        lens = [len(tokenizer.apply_chat_template(r['prompt']+r[k], tokenize=True, add_generation_prompt=False)) for k in ('chosen','rejected')]
        return plen, max(lens)
    all_lengths = [(r, *lengths(r)) for r in train+val]
    max_prompt = max(x[1] for x in all_lengths)
    max_total = max(x[2] for x in all_lengths)
    print(f'Tokens max: prompt={max_prompt}, full={max_total}', flush=True)
    if max_total+4 > 2048:
        raise ValueError('At least one sample exceeds inference context; do not truncate silently')
    if a.smoke:
        # Exercise long NLU prompts and non-NLU prompts, not just short examples.
        chosen_rows = []
        for task in sorted({r['task'] for r in train}):
            chosen_rows.append(max((r for r in train if r['task']==task), key=lambda r:lengths(r)[1]))
        # Three NLU languages, plus one longest from every academic/generation task.
        for lang in ('fr','en','arabizi'):
            row = max((r for r in train if r['task']=='understand' and r['language']==lang),key=lambda r:lengths(r)[1])
            if row['id'] not in {r['id'] for r in chosen_rows}: chosen_rows.append(row)
        train = sorted(chosen_rows,key=lambda r:lengths(r)[1],reverse=True)
        val = sorted(val,key=lambda r:lengths(r)[1],reverse=True)[:3]
    a.output.mkdir(parents=True)
    run = {'mode':'smoke' if a.smoke else 'pilot', 'base':base_id, 'adapter_sha256':adapter_sha,
           'data_sha256':manifest['sha256'], 'train_ids':[r['id'] for r in train], 'validation_ids':[r['id'] for r in val],
           'versions':{m.__name__:m.__version__ for m in (torch,trl,transformers,peft,datasets,accelerate,bitsandbytes)},
           'gpu':torch.cuda.get_device_name(0), 'max_prompt_tokens':max_prompt,'max_sequence_tokens':max_total,
           'train_language_counts':dict(Counter(r['language'] for r in train)), 'seed':42,
           'reference':'frozen copy of SFT adapter', 'data_status':manifest['status']}
    (a.output/'run_config.json').write_text(json.dumps(run,indent=2),encoding='utf-8')
    torch.cuda.reset_peak_memory_stats()
    quant = BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=torch.float16)
    base = AutoModelForCausalLM.from_pretrained(base_id,quantization_config=quant,device_map={'':0},dtype=torch.float16,local_files_only=True,low_cpu_mem_usage=True,attn_implementation='sdpa')
    base.config.use_cache=False
    base=prepare_model_for_kbit_training(base,use_gradient_checkpointing=True,gradient_checkpointing_kwargs={'use_reentrant':False})
    model=PeftModel.from_pretrained(base,str(a.adapter),adapter_name='default',is_trainable=True)
    model.load_adapter(str(a.adapter),adapter_name='reference',is_trainable=False)
    model.set_adapter('default')
    def adapter_state(name):
        return {n:p.detach().cpu().clone() for n,p in model.named_parameters() if f'.{name}.' in n and 'lora_' in n}
    ref_before=adapter_state('reference')
    policy_before=adapter_state('default')
    if not ref_before or len(ref_before)!=len(policy_before): raise RuntimeError('Missing adapter weights')
    for n,t in ref_before.items():
        if not torch.equal(t,policy_before[n.replace('.reference.','.default.')]): raise RuntimeError('Policy/reference initial weights differ')
    active=[n for n,p in model.named_parameters() if p.requires_grad]
    if not active or any('.default.' not in n or 'lora_' not in n for n in active): raise RuntimeError('Unexpected trainable parameter')
    print('Trainable:',sum(p.numel() for p in model.parameters() if p.requires_grad),flush=True)
    def ds(rows):return Dataset.from_list([{k:r[k] for k in ('prompt','chosen','rejected')} for r in rows])
    args=DPOConfig(output_dir=str(a.output/'checkpoints'), beta=0.1,learning_rate=5e-6,
        num_train_epochs=1, max_steps=2 if a.smoke else -1,
        per_device_train_batch_size=1,per_device_eval_batch_size=1,gradient_accumulation_steps=4,
        gradient_checkpointing=True,gradient_checkpointing_kwargs={'use_reentrant':False},fp16=True,bf16=False,
        optim='adamw_torch',max_grad_norm=1.0,logging_steps=1,logging_first_step=True,logging_nan_inf_filter=False,
        eval_strategy='no' if a.smoke else 'epoch',save_strategy='no',report_to='none',seed=42,data_seed=42,
        max_prompt_length=max_prompt+4,max_completion_length=None,max_length=max_total+4,
        model_adapter_name='default',ref_adapter_name='reference',use_logits_to_keep=True,
        precompute_ref_log_probs=False,dataloader_num_workers=0,dataloader_pin_memory=False,
        remove_unused_columns=False,disable_dropout=True)
    trainer=DPOTrainer(model=model,ref_model=None,args=args,train_dataset=ds(train),eval_dataset=ds(val),processing_class=tokenizer)
    t=time.perf_counter();result=trainer.train();evaluation=trainer.evaluate();seconds=time.perf_counter()-t
    if not math.isfinite(float(result.training_loss)) or not math.isfinite(float(evaluation['eval_loss'])):
        raise RuntimeError('Nonfinite loss')
    ref_after=adapter_state('reference');policy_after=adapter_state('default')
    if any(not torch.equal(v,ref_after[k]) for k,v in ref_before.items()):raise RuntimeError('Reference changed')
    if not any(not torch.equal(v,policy_after[k]) for k,v in policy_before.items()):raise RuntimeError('Policy did not update')
    if digest(a.adapter/'adapter_model.safetensors')!=adapter_sha:raise RuntimeError('Original SFT changed')
    report={'status':'PASS','smoke':a.smoke,'train_metrics':result.metrics,'eval_metrics':evaluation,
            'history':trainer.state.log_history,'duration_seconds':round(seconds,2),
            'peak_allocated_gib':round(torch.cuda.max_memory_allocated()/2**30,3),
            'peak_reserved_gib':round(torch.cuda.max_memory_reserved()/2**30,3),
            'reference_unchanged':True,'policy_updated':True,'original_adapter_unchanged':True}
    if not a.smoke:
        model.set_adapter('default')
        model.save_pretrained(str(a.output/'adapter'),selected_adapters=['default'],safe_serialization=True)
        tokenizer.save_pretrained(str(a.output/'adapter'))
    (a.output/'report.json').write_text(json.dumps(report,indent=2,default=str),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='history'},indent=2,default=str),flush=True)

if __name__=='__main__':main()
