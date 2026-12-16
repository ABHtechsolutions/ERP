from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID
from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import Connection, text
from app.modules import staff_operations as ops

class Activity(BaseModel):
    id: UUID
    kind: Literal["event","club","mentorship"]
    title: Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=180)]
    description: str = Field(max_length=4000)
    capacity: int = Field(strict=True,ge=1,le=100000)
    opens_at: datetime
    closes_at: datetime
    starts_at: datetime
    ends_at: datetime
    published: Literal[True] = True
    cancelled: Literal[False] = False

    @model_validator(mode="after")
    def dates(self):
        dates=(self.opens_at,self.closes_at,self.starts_at,self.ends_at)
        if any(v.tzinfo is None for v in dates):raise ValueError("Use dates with a timezone")
        if not self.opens_at<self.closes_at<=self.starts_at<self.ends_at:raise ValueError("Registration must close before the activity starts")
        return self

class Decision(BaseModel):
    status: Literal["registered","rejected","attended"]
    reason: ops.Note

def overview(c:Connection):
    return {"activities":ops.rows(c,"SELECT * FROM portal.campus_activities ORDER BY starts_at,id LIMIT 200"),
      "participations":ops.rows(c,"SELECT * FROM portal.campus_participations ORDER BY created_at DESC LIMIT 200"),
      "history":ops.rows(c,"SELECT * FROM portal.campus_participation_history ORDER BY created_at DESC LIMIT 500")}

def save(c:Connection,body:Activity):
    data=body.model_dump();data["target"]=data.pop("id")
    ops.run(c,"""SELECT portal.save_campus_activity(:target,:kind,:title,:description,:capacity,
        :opens_at,:closes_at,:starts_at,:ends_at,:published,:cancelled)""",data)

def change(c:Connection,target:UUID,cancel:bool):
    outcome=c.scalar(text("SELECT portal.join_campus_activity(:id,:cancel)"),{"id":target,"cancel":cancel})
    if outcome=="missing":raise HTTPException(404,"Activity not found")
    if outcome!="ok":raise HTTPException(409,"Activity is closed, full, or already requested")
