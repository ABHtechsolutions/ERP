from datetime import datetime
from typing import Annotated,Literal
from uuid import UUID
from pydantic import BaseModel,Field,StringConstraints,model_validator
from app.modules import staff_operations as ops
class Option(BaseModel):
    offering_id:UUID
    capacity:int=Field(strict=True,ge=1,le=100000)
class Window(BaseModel):
    id:UUID
    program_id:UUID
    semester_id:UUID
    semester_number:int=Field(strict=True,ge=1,le=32767)
    opens_at:datetime
    closes_at:datetime
    options:list[Option]=Field(min_length=1,max_length=100)
    @model_validator(mode="after")
    def dates(self):
        if self.opens_at.tzinfo is None or self.closes_at.tzinfo is None or self.opens_at>=self.closes_at:raise ValueError("Use ordered dates with a timezone")
        if len({o.offering_id for o in self.options})!=len(self.options):raise ValueError("Duplicate course options")
        return self
class Request(BaseModel):
    id:UUID
    window_id:UUID
    kind:Literal["semester","elective","add","drop"]
    offering_id:UUID|None=None
    reason:Annotated[str,StringConstraints(strip_whitespace=True,min_length=5,max_length=1000)]
    @model_validator(mode="after")
    def offering(self):
        if (self.kind=="semester")!=(self.offering_id is None):raise ValueError("Select a course for elective, add or drop requests")
        return self
class Review(BaseModel):
    approve:bool
    reason:ops.Note
