"""Human connection credentials never enter GIS Task/Run input contracts."""
from typing import Literal
from pydantic import Field,SecretStr,field_validator
from ..schemas import StrictModel,DataRef

class ConnectionRef(DataRef):
    kind: Literal['connection']

class DatabaseConnect(StrictModel):
    name: str = Field(min_length=1,max_length=100)
    host: str = Field(default='127.0.0.1',min_length=1,max_length=253)
    port: int = Field(default=5432,ge=1024,le=65535,strict=True)
    dbname: str = Field(min_length=1,max_length=100)
    user: str = Field(min_length=1,max_length=100)
    password: SecretStr
    sslmode: Literal['disable','require','verify-full'] = 'require'
    @field_validator('name','host','dbname','user')
    @classmethod
    def plain(cls,value):
        if not value.strip() or any(ord(c)<32 for c in value):raise ValueError('invalid connection field')
        return value.strip()

class ConnectionInput(StrictModel):
    connection: ConnectionRef

class TableInput(ConnectionInput):
    table: str = Field(min_length=1,max_length=63,description='Table identifier, not SQL')
    schema_name: str = Field(default='public',min_length=1,max_length=63,description='PostgreSQL schema')

class QueryInput(ConnectionInput):
    sql: str = Field(min_length=1,max_length=8000,description='One readonly SELECT; no write CTEs, external functions or catalog tables')
    limit: int = Field(default=100,ge=1,le=1000,strict=True)

class ExportInput(TableInput):
    where: str = Field(default='',max_length=4000,description='Optional readonly WHERE expression')
    limit: int = Field(default=1000,ge=1,le=10000,strict=True)
    source_crs: str | None = Field(default=None,pattern='^EPSG:[0-9]{4,6}$',description='Required only when source geometry SRID is unknown')
