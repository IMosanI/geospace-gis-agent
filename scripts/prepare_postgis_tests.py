"""Prepare credentials for a disposable CI PostGIS database only.

Admin values are supplied explicitly through test-only environment variables.
Nothing probes installed/user credentials. Normal developers can supply two
private config files to pytest instead of running this CI helper.
"""
import json,os,secrets
from pathlib import Path
import psycopg
from psycopg import sql


def main():
    dbname=os.environ.get('GEOSPACE_TEST_DB_NAME','geospace_test')
    if not dbname.startswith('geospace_test'):raise SystemExit('only a disposable geospace_test database is accepted')
    directory=Path(os.environ.get('GEOSPACE_TEST_CONFIG_DIR','.state/postgis-ci')).resolve()
    directory.mkdir(parents=True,exist_ok=True);directory.chmod(0o700)
    admin={'host':os.environ.get('GEOSPACE_TEST_DB_HOST','127.0.0.1'),'port':int(os.environ.get('GEOSPACE_TEST_DB_PORT','5432')),'dbname':dbname,'user':os.environ.get('GEOSPACE_TEST_DB_ADMIN','postgres'),'password':os.environ['GEOSPACE_TEST_DB_ADMIN_PASSWORD']}
    if admin['host']!='127.0.0.1':raise SystemExit('CI preparation is restricted to its local disposable service')
    password=secrets.token_urlsafe(32)
    with psycopg.connect(**admin,autocommit=True) as connection:
        connection.execute('CREATE EXTENSION IF NOT EXISTS postgis')
        exists=connection.execute("SELECT 1 FROM pg_roles WHERE rolname='gis_reader'").fetchone()
        operation='ALTER ROLE' if exists else 'CREATE ROLE'
        connection.execute(sql.SQL(operation+' gis_reader LOGIN PASSWORD {}').format(sql.Literal(password)))
        connection.execute('GRANT USAGE ON SCHEMA public TO gis_reader')
    reader={'name':'Disposable CI PostGIS','host':'127.0.0.1','port':admin['port'],'dbname':dbname,'user':'gis_reader','password':password,'sslmode':'disable'}
    for filename,value in [('admin.json',admin),('reader.json',reader)]:
        target=directory/filename;target.write_text(json.dumps(value));target.chmod(0o600)
    print('Disposable PostGIS test configs prepared; credentials are not printed')


if __name__=='__main__':main()
