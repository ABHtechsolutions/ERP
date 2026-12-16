from typing import Annotated,Literal
from uuid import UUID
from pydantic import BaseModel,StringConstraints,Field
from app.modules import staff_operations as ops
class Profile(BaseModel):
    headline:Annotated[str,StringConstraints(strip_whitespace=True,max_length=200)]
    bio:Annotated[str,StringConstraints(strip_whitespace=True,max_length=2000)]
    career:Annotated[str,StringConstraints(strip_whitespace=True,max_length=500)]
    visible:bool=False
class Post(BaseModel):
    id:UUID
    kind:Literal["community","referral"]
    body:Annotated[str,StringConstraints(strip_whitespace=True,min_length=5,max_length=4000)]
class Review(BaseModel):
    profile:bool
    approve:bool
    reason:ops.Note
