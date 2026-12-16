from datetime import datetime
from typing import Annotated
from uuid import UUID
from pydantic import BaseModel,Field,StringConstraints
from app.modules import staff_operations as ops
class Scheme(BaseModel):
    id:UUID
    title:Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=180)]
    requirements:Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=4000)]
    amount_paise:int=Field(strict=True,ge=1,le=10000000000)
    closes_at:datetime
class Application(BaseModel):
    id:UUID
    scheme_id:UUID
    invoice_id:UUID
    document_id:UUID
    statement:Annotated[str,StringConstraints(strip_whitespace=True,min_length=5,max_length=2000)]
class Review(BaseModel):
    propose:bool
    reason:ops.Note
