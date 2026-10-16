import os
import re
from urllib.parse import urlsplit, urlunsplit
from pydantic import Field, SecretStr, field_validator
from ..schemas import StrictModel
from ..registry import ToolError


def endpoint(value, *, policy=True):
    try:
        parts=urlsplit(value)
        if parts.scheme not in ('http','https') or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment or parts.port is not None and not 1<=parts.port<=65535:
            raise ValueError()
        if not re.fullmatch(r'(?:/[A-Za-z0-9_-]+)*',parts.path.rstrip('/')):
            raise ValueError()
        if parts.hostname not in ('localhost','127.0.0.1','::1') and parts.scheme!='https':
            raise ValueError()
        if policy and parts.hostname.lower() not in {host.strip().lower() for host in os.environ.get('GEOSPACE_GEOSERVER_HOSTS','localhost,127.0.0.1,::1').split(',') if host.strip()}:
            raise ToolError('GeoServer主机未获GIS服务允许，请配置GEOSPACE_GEOSERVER_HOSTS',422)
        if any(ord(c)<33 or ord(c)==127 for c in value):raise ValueError()
        return urlunsplit((parts.scheme,parts.netloc.lower(),parts.path.rstrip('/'),'',''))
    except (ValueError,TypeError):
        raise ToolError('GeoServer地址应为无登录参数的服务根地址；远程服务需HTTPS',422) from None


def checked_name(value):
    if not isinstance(value,str) or not 1<=len(value)<=100 or not (value[0].isalnum() or value[0]=='_') or '..' in value or any(not (c.isalnum() or c in '_.-') for c in value):
        raise ToolError('名称仅支持字母、数字、中文、下划线、短横线及单点号',422)
    return value


Name=Field(min_length=1,max_length=100)


class Connect(StrictModel):
    name:str=Field(min_length=1,max_length=200)
    endpoint:str=Field(min_length=1,max_length=2048)
    user:str=Field(min_length=1,max_length=200)
    password:SecretStr=Field(min_length=1,max_length=1024)

    @field_validator('name','user')
    @classmethod
    def clean(cls,value):
        if not value.strip() or any(ord(c)<32 for c in value):raise ValueError('invalid connection label')
        return value.strip()


class Write(StrictModel):
    request_key:str=Field(min_length=1,max_length=128,pattern=r'^[A-Za-z0-9-]+$')


class WorkspaceCreate(Write):
    name:str=Name

    @field_validator('name')
    @classmethod
    def valid(cls,value):return checked_name(value)


class Catalog(StrictModel):
    workspace:str=Name

    @field_validator('workspace')
    @classmethod
    def valid(cls,value):return checked_name(value)


class Publish(Write,Catalog):
    store_name:str=Name

    @field_validator('store_name')
    @classmethod
    def valid_store(cls,value):return checked_name(value)


class ShapefilePublish(Publish):
    filename:str=Field(min_length=1,max_length=200)
    content_base64:str=Field(min_length=1,max_length=22369624)


class PostgisPublish(Publish):
    database_connection_id:str=Field(min_length=1,max_length=128)
    schema_name:str=Field(min_length=1,max_length=63)
    table:str=Field(min_length=1,max_length=63)
    share_database_credentials:bool=Field(strict=True)


class LayerSelection(Catalog):
    layer_name:str=Name

    @field_validator('layer_name')
    @classmethod
    def valid_layer(cls,value):return checked_name(value)


class RemoveLayer(Write,LayerSelection):
    confirm_name:str=Field(min_length=1,max_length=201)


class MapLayer(Write,LayerSelection):
    name:str=Field(min_length=1,max_length=200)
