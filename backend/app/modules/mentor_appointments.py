from datetime import datetime
from typing import Annotated
from uuid import UUID
from fastapi import HTTPException
from pydantic import BaseModel, StringConstraints,model_validator
from sqlalchemy import text
from app.modules import staff_operations as ops

class Slot(BaseModel):
    id:UUID
    starts_at:datetime
    ends_at:datetime
    location:Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=200)]
    @model_validator(mode="after")
    def dates(self):
        if self.starts_at.tzinfo is None or self.ends_at.tzinfo is None or self.starts_at>=self.ends_at:raise ValueError("Use an ordered time range with a timezone")
        return self

class Booking(BaseModel):
    id:UUID
    slot_id:UUID|None=None
    replaces:UUID|None=None
    reason:Annotated[str,StringConstraints(strip_whitespace=True,min_length=5,max_length=1000)]
    cancel:bool=False
    @model_validator(mode="after")
    def target(self):
        if self.cancel and self.replaces is None or not self.cancel and self.slot_id is None:raise ValueError("Select a slot or existing booking")
        return self

def change(c,body):
    result=c.scalar(text("SELECT portal.change_mentor_booking(:id,:slot_id,:replaces,:reason,:cancel)"),body.model_dump())
    if result=="missing":raise HTTPException(404,"Assigned mentor slot or own booking not found")
    if result!="ok":raise HTTPException(409,"The slot is unavailable or the booking can no longer be changed")
