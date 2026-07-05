from typing import List
from pydantic import BaseModel


class ImpactCapability(BaseModel):
    id: str
    label: str
    evidence: str


class ImpactRoute(BaseModel):
    method: str
    path: str
    handler: str


class ImpactSymbol(BaseModel):
    name: str
    type: str


class FileImpactResponse(BaseModel):
    file_path: str
    file_name: str
    capabilities: List[ImpactCapability]
    routes: List[ImpactRoute]
    symbols: List[ImpactSymbol]
    dependent_files: List[str]
    dependent_file_count: int
    transitive_dependent_count: int
    downstream_summary: str
