import test from 'node:test';
import assert from 'node:assert/strict';
import {applySelectionMethod,clausesToSql,queryAttributeIndices,queryFields,uniqueQueryValues} from '../src/workbench/attributeQuery.mjs';
const collection={type:'FeatureCollection',features:[
 {id:'duplicate',properties:{n:12,name:"O'Brien",active:true}},
 {id:'duplicate',properties:{n:'12',name:'公园100%_A',active:false}},
 {id:3,properties:{n:2,name:'公园 B',active:true}},
 {properties:{n:null,name:null}}, {properties:{}},
]};
const query=(sql,options)=>queryAttributeIndices(collection,sql,options);
test('six selection methods use set operations instead of map toggle semantics',()=>{
 const expected={new:[1,2],add:[0,1,2],remove:[0],subset:[1],switch:[2,3],clear:[]};
 for(const [method,value] of Object.entries(expected))assert.deepEqual(applySelectionMethod([0,1,1,-1,4],[1,2,2,-1],4,method),value,method);
 assert.deepEqual(applySelectionMethod([],[],3,'switch'),[0,1,2]);
 assert.deepEqual(applySelectionMethod([],[],3,'subset'),[]);assert.throws(()=>applySelectionMethod([],[],3,'toggle'),/未知/);
});
test('SQL compares typed numbers, text and booleans without implicit coercion',()=>{
 assert.deepEqual(query('"n" = 12'),[0]);assert.deepEqual(query('"n" = \'12\''),[1]);
 assert.deepEqual(query('"n" >= 2 AND "active" = TRUE'),[0,2]);
 assert.deepEqual(query('"active" = FALSE'),[1]);assert.deepEqual(query('"n" BETWEEN 2 AND 12'),[0,2]);
});
test('NULL uses SQL three-valued logic, including NOT, IN and missing properties',()=>{
 assert.deepEqual(query('"n" = NULL'),[]);assert.deepEqual(query('"n" IS NULL'),[3,4]);
 assert.deepEqual(query('NOT ("n" = 12)'),[1,2]);
 assert.deepEqual(query('"n" NOT IN (12, NULL)'),[]);
 assert.deepEqual(query('"n" IN (12, \'12\', NULL)'),[0,1]);
 assert.deepEqual(query('"n" IS NOT NULL AND NOT ("n" = 12 OR "n" = \'12\')'),[2]);
 assert.deepEqual(query('"n" = 12',{invert:true}),[1,2,3,4]);
});
test('SQL respects AND precedence, parentheses, unary NOT and inclusive BETWEEN',()=>{
 assert.deepEqual(query('"n" = 12 OR "n" = 2 AND "active" = FALSE'),[0]);
 assert.deepEqual(query('("n" = 12 OR "n" = 2) AND "active" = FALSE'),[]);
 assert.deepEqual(query('NOT NOT ("n" BETWEEN 2 AND 12)'),[0,2]);
 assert.deepEqual(query('"n" NOT BETWEEN 2 AND 12'),[1]);
});
test('LIKE and clause builders escape literal wildcards, apostrophes, Unicode and newlines',()=>{
 assert.deepEqual(query('"name" LIKE \'公园%\''),[1,2]);
 assert.deepEqual(query('"name" LIKE \'公园100!%!_A\' ESCAPE \'!\''),[1]);
 assert.deepEqual(query('"name" = \'O\'\'Brien\''),[0]);
 const fields=queryFields(collection),field=fields.find(f=>f.label==='name');
 for(const [operator,value,result] of [['contains','%_',[1]],['starts','公园',[1,2]],['ends',"'Brien",[0]]]){
  const sql=clausesToSql([{field:field.key,operator,type:'text',value}], 'and', fields);assert.deepEqual(query(sql),result);
 }
 const multiline={features:[{properties:{name:'a\nb'}},{properties:{name:'a😀b'}}]};
 assert.deepEqual(queryAttributeIndices(multiline,'"name" LIKE \'a_b\''),[0,1]);
});
test('visual clauses round-trip SQL for numeric ranges, lists, mixed boolean groups and nulls',()=>{
 const fields=queryFields(collection),key=name=>fields.find(f=>f.label===name).key;
 const sql=clausesToSql([{field:key('n'),operator:'between',type:'number',value:'2',upper:'12'},{field:key('active'),operator:'eq',type:'boolean',value:'true'}],'and',fields);
 assert.deepEqual(query(sql),[0,2]);
 assert.deepEqual(query(clausesToSql([{field:key('n'),operator:'in',value:'[12,"12"]'},{field:key('name'),operator:'is_null'}],'or',fields)),[0,1,3,4]);
 assert.throws(()=>clausesToSql([{field:key('n'),operator:'eq',type:'number',value:''}],'and',fields),/有效数值/);
 assert.throws(()=>clausesToSql([{field:key('n'),operator:'in',value:'[{}]'}],'and',fields),/值列表/);
});
test('original indices and duplicate IDs stay distinct; ID reference does not shadow properties',()=>{
 assert.deepEqual(query('@id = \'duplicate\''),[0,1]);assert.deepEqual(query('@ID = 3'),[2]);
 const special={features:[{id:'real',properties:JSON.parse('{"@id":"property","__proto__":7,"toString":"safe","a\\\"b":"value"}')},{properties:{}}]};
 for(const sql of ['@id = \'real\'','"@id" = \'property\'','"__proto__" = 7','"toString" = \'safe\'','"a""b" = \'value\''])assert.deepEqual(queryAttributeIndices(special,sql),[0]);
 assert.deepEqual(queryAttributeIndices(special,'"toString" IS NULL'),[1]);
});
test('unique values preserve scalar types, omit JSON objects and report bounded result size',()=>{
 const field=queryFields(collection).find(f=>f.label==='n');assert.deepEqual(uniqueQueryValues(collection,field.ref).values,[2,12,'12',null]);
 const many={features:Array.from({length:500},(_,index)=>({properties:{value:index}}))};const list=uniqueQueryValues(many,{kind:'property',name:'value'});assert.equal(list.total,500);assert.equal(list.values.length,200);
});
test('invalid or unsupported SQL is rejected instead of changing the selection',()=>{
 for(const sql of ['', '"absent" = 1','"n" = 12; DROP TABLE x','"n" = 1 trailing','ABS("n") = 1','"n" IN ()','"name" LIKE 1','"name" LIKE \'a!\' ESCAPE \'!\'','"n" IS TRUE','"n" = 1e999','('.repeat(34)+'"n" = 1'+')'.repeat(34)])assert.throws(()=>query(sql),undefined,sql);
 assert.throws(()=>query(Array(200).fill('"n" = 1').join(' OR ')),/表达式过长/);
 const repeated={features:[{properties:{name:'a'.repeat(200)}}]};
 assert.deepEqual(queryAttributeIndices(repeated,'"name" LIKE \''+'%a'.repeat(30)+'%b\''),[]);
});
