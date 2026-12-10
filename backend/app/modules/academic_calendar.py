"""Shared academic calendar input and bounded read validation."""
from datetime import date
from typing import Literal
from uuid import UUID
from fastapi import HTTPException
from pydantic import BaseModel,Field,model_validator

class Event(BaseModel):
    program: UUID | None = None
    term: int | None = Field(default=None,ge=1,le=32767)
    kind: Literal['academic','holiday']
    title: str = Field(min_length=1,max_length=180)
    details: str = Field(default='',max_length=4000)
    starts_on: date
    ends_on: date

    @model_validator(mode='after')
    def valid_scope_and_dates(self):
        if self.term is not None and self.program is None:
            raise ValueError('Choose a program for semester-specific dates')
        window(self.starts_on,self.ends_on)
        if not self.title.strip():raise ValueError('Enter a title')
        return self

class Action(BaseModel):
    action: Literal['submit','publish','reject','request_cancellation','cancel','reject_cancellation']
    reason: str = Field(min_length=1,max_length=4000)


def window(start:date,end:date):
    if not 1901<=start.year<=9997 or not 1901<=end.year<=9997 or not 0<=(end-start).days<366:
        raise HTTPException(422,'Choose an inclusive calendar range up to 366 days between 1901 and 9997')
