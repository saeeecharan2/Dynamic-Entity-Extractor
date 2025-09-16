from typing import Dict, Optional, Any, Literal, List, Union
from pydantic import BaseModel, Field

# Dynamic entity spec as provided by the user schema
class EntitySpec(BaseModel):
    type: Literal["string","number","boolean","array","object"] = "string"
    description: Optional[str] = None
    examples: Optional[List[Any]] = None
    pattern: Optional[str] = Field(default=None, description="Named pattern like 'email', 'phone', 'date', or a raw regex")
    required: Optional[bool] = False
    properties: Optional[Dict[str, "EntitySpec"]] = None  # for object types

EntitySpec.model_rebuild()

class ExtractSchema(BaseModel):
    entities: Dict[str, EntitySpec] = Field(default_factory=dict)

class ExtractRequest(BaseModel):
    schema: ExtractSchema
