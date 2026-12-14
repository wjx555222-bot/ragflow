"""Strict parsing of optional model opinions; never mark them as ground truth."""
import json
from pydantic import BaseModel,ConfigDict,Field
from typing import Literal


class Opinion(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    index:int=Field(ge=0)
    verdict:Literal['supported','contradicted','insufficient']
    explanation:str=Field(min_length=1,max_length=1000)
    support_quote:str=Field(max_length=1500)


class Opinions(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    verdicts:list[Opinion]=Field(max_length=10)


def parse_opinions(raw,contexts):
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result: raise ValueError('Duplicate review key')
            result[key]=value
        return result
    raw=raw.strip()
    if raw.startswith('```json\n') and raw.endswith('```'): raw=raw[8:-3].strip()
    data=json.loads(raw,object_pairs_hook=unique,parse_constant=lambda value:(_ for _ in ()).throw(ValueError('Nonfinite value')))
    rows=Opinions.model_validate(data).verdicts
    if len(rows)!=len(contexts) or {row.index for row in rows}!=set(contexts): raise ValueError('Review indices do not match sources')
    for row in rows:
        if row.verdict in ('supported','contradicted') and (not row.support_quote or row.support_quote not in contexts[row.index]):
            raise ValueError('Review evidence quote not in supplied context')
    return [row.model_dump() for row in rows]
