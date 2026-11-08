import test from 'node:test';
import assert from 'node:assert/strict';
import {connectionPayload,databaseTask} from '../src/workbench/databaseForm.mjs';
import {validateCall} from '../src/gateway.mjs';
const connection={id:'actual-connection',connected:true};
test('human connection form parses port without adding task state or DSNs',()=>{
 const input={name:' Local ',host:'127.0.0.1',port:'15432',dbname:'fixture',user:'readonly',password:'synthetic-only',sslmode:'disable'};
 assert.deepEqual(connectionPayload(input),{...input,name:'Local',port:15432});
 for(const port of ['',true,'1e999','1.5','100','65536'])assert.throws(()=>connectionPayload({...input,port}));
 assert.throws(()=>connectionPayload({...input,sslmode:'trust'}));
});
test('query task binds the connection ID and preserves actual SQL without credentials',()=>{
 const input=databaseTask('db.query',{...connection,password:'synthetic'},{sql:' SELECT name FROM public.points ',queryLimit:'5'});
 assert.deepEqual(input,{connection:{kind:'connection',id:connection.id},sql:'SELECT name FROM public.points',limit:5});
 assert.equal(JSON.stringify(input).includes('synthetic'),false);
 for(const values of [{sql:'',queryLimit:'1'},{sql:'SELECT 1',queryLimit:'0'},{sql:'SELECT 1',queryLimit:'1001'}])assert.throws(()=>databaseTask('db.query',connection,values));
 assert.throws(()=>databaseTask('db.query',{...connection,connected:false},{sql:'SELECT 1',queryLimit:'1'}));
});
test('spatial import remains table-based and requires unknown CRS explicitly',()=>{
 const values={table:{schema_name:'public',table_name:'points',srid:4326},exportLimit:'10',where:' value > 1 '};
 assert.deepEqual(databaseTask('db.export',connection,values),{connection:{kind:'connection',id:connection.id},schema_name:'public',table:'points',where:'value > 1',limit:10});
 assert.throws(()=>databaseTask('db.export',connection,{...values,table:{...values.table,srid:0}}));
 assert.equal(databaseTask('db.export',connection,{...values,table:{...values.table,srid:0},sourceCrs:'EPSG:3857'}).source_crs,'EPSG:3857');
 assert.throws(()=>databaseTask('db.export',connection,{...values,exportLimit:'10001'}));
 assert.throws(()=>databaseTask('db.export',connection,{...values,sourceCrs:'https://crs.invalid'}));
});
test('authenticated proxy exposes only the human connection operations and scoped metadata',()=>{
 for(const path of ['/v1/projects/p/connections','/v1/projects/p/connections/c/tables'])assert.equal(validateCall({path}).path,path);
 for(const path of ['/v1/projects/p/connections','/v1/projects/p/connections/c/reconnect','/v1/projects/p/connections/c/disconnect','/v1/projects/p/connections/c/table-info'])assert.equal(validateCall({method:'POST',path,body:{}}).path,path);
 for(const path of ['/v1/connections','/v1/projects/p/connections/c/password','/v1/projects/p/connections/c/query','/operation/task'])assert.throws(()=>validateCall({path}));
 assert.throws(()=>validateCall({method:'POST',path:'/v1/projects/p/connections/c/sql',body:{}}));
});
