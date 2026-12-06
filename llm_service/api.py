
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from threading import Lock
from inference import llm
import time
import logging

app = FastAPI(
    title="SmartCampus LLM Service",
    description="Local Qwen2.5-1.5B with QLoRA",
    version="1.0.0"
)

generation_lock = Lock()
logger = logging.getLogger(__name__)


# 1. Request schema
class GenerateRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    context: str = Field(default="", max_length=6000)


# 2. Health check
@app.get("/health")
def health():

    return {
        "status": "running",
        "model": "Qwen2.5-1.5B-Instruct",
        "method": "QLoRA NF4",
        "deployment": "local",
        "model_loaded": llm.model is not None
    }


# 3. Generate response
@app.post("/generate")
def generate(request: GenerateRequest):

    try:
        with generation_lock:

            start = time.perf_counter()

            response = llm.generate(
                question=request.question,
                context=request.context
            )

            elapsed = time.perf_counter() - start

        return {
            "status": "success",
            "question": request.question,
            "response": response,
            "latency_seconds": round(elapsed, 3)
        }

    except Exception:
        logger.exception("LLM generation failed")

        raise HTTPException(
            status_code=500,
            detail="Local LLM generation failed."
        )
