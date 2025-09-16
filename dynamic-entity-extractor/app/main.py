from fastapi import FastAPI, File, UploadFile, Form, HTTPException
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from .schemas import ExtractSchema
from .parser import parse_document
from .extractor import ExtractionEngine
import json

app = FastAPI(title="Dynamic Entity Extractor Service") # Create Fast APP

@app.post("/extract") 
async def extract(
    file: UploadFile = File(..., description="Document file (PDF, Word, etc.)"), 
    schema: str = Form(..., description="JSON schema with entity definitions"),
):
    try:
        schema_dict = json.loads(schema)   
        schema_model = ExtractSchema(**schema_dict) 
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid schema JSON: {e}")

    content = await file.read() 
    parsed = parse_document(content, file.filename)

    engine = ExtractionEngine(schema_model, enable_spacy=True, enable_hf=False)
    extracted = engine.extract(parsed.text)

    return JSONResponse(content=extracted)
