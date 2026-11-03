import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';

export async function runTests() {
  const code = await readFile(new URL('../app/static/progress.js', import.meta.url),'utf8');
  function setup(responses) {
    const fields = new Map(['.job-stage','.job-detail','.job-timing','.job-connection'].map(k=>[k,{textContent:''}]));
    const panel = {dataset:{jobUrl:'/v/test/status'},querySelector:selector=>fields.get(selector)};
    const timers=[], calls=[], events={};
    let reloads=0;
    const window = {addEventListener:(key,fn)=>{events[key]=fn;},location:{reload:()=>{reloads++;}}};
    const fetch = async (url,options) => {
      calls.push({url,options});
      const state = responses.shift();
      if (state instanceof Error) throw state;
      return {ok:true,json:async()=>state};
    };
    vm.runInNewContext(code,{document:{querySelectorAll:()=>[panel]},window,fetch,setTimeout:fn=>{timers.push(fn);}});
    return {fields,timers,calls,events,panel,reloads:()=>reloads};
  }
  const state = {busy:true,stage:'comments',stage_label:'Загрузка комментариев',detail:'Получение комментариев: страница 7',elapsed:'10 сек',updated_label:'03.11.2026 02:02:03 CET'};
  let app = setup([state,{...state,busy:false,stage:'done',stage_label:'Готово'}]);
  await app.timers.shift()();
  assert.equal(app.fields.get('.job-stage').textContent,'Загрузка комментариев');
  assert.match(app.fields.get('.job-timing').textContent,/10 сек.*02:02:03/);
  assert.equal(app.reloads(),0);
  await app.timers.shift()();
  assert.equal(app.reloads(),1);
  assert.equal(app.timers.length,0);
  assert.ok(app.calls.every(call=>call.url==='/v/test/status'&&call.options.cache==='no-store'));
  app=setup([new Error('offline')]);
  await app.timers.shift()();
  assert.equal(app.timers.length,0);
  assert.match(app.fields.get('.job-connection').textContent,/Повторная загрузка не запускалась/);
  app=setup([state]);
  app.events.pagehide();
  await app.timers.shift()();
  assert.equal(app.calls.length,0);
  app=setup([{...state,detail:'<script>untrusted</script>'}]);
  await app.timers.shift()();
  assert.equal(app.fields.get('.job-detail').textContent,'<script>untrusted</script>');
  return 'Статус: смена этапа, время, завершение, локальный API, ошибка сети, уход со страницы и безопасный текст — OK';
}
