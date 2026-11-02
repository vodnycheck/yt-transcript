import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';

export async function runTests() {
  const code = await readFile(new URL('../app/static/share.js', import.meta.url), 'utf8');
  async function scenario({secure=true, native, clipboard, canShare, copy=true}={}) {
    const elements = new Map();
    for (const id of ['share-transcript','share-status','share-dialog','share-text','share-copy-status','copy-share-text']) {
      const item = {textContent:'', value:'', dataset:{title:'Название'}, listeners:{}, disabled:false, open:false,
        addEventListener(type,listener) {this.listeners[type]=listener;}, showModal() {this.open=true;},
        focus() {}, select() {this.selected=true;}, setSelectionRange() {}};
      elements.set(id,item);
    }
    const document = {getElementById:id=>elements.get(id), querySelectorAll:()=>[{textContent:' Первый сегмент '},{textContent:'второй сегмент'}], execCommand:()=>copy};
    const navigator = {share:native, canShare, clipboard:clipboard ? {writeText:clipboard} : undefined};
    vm.runInNewContext(code,{document,navigator,window:{isSecureContext:secure}});
    await elements.get('share-transcript').listeners.click();
    assert.equal(elements.get('share-transcript').disabled,false);
    return elements;
  }
  let sent, copied;
  await scenario({native:async data=>{sent=data;}});
  assert.deepEqual(JSON.parse(JSON.stringify(sent)),{title:'Название',text:'Первый сегмент второй сегмент'});
  let result = await scenario({clipboard:async text=>{copied=text;}});
  assert.equal(copied,'Первый сегмент второй сегмент');
  assert.equal(result.get('share-dialog').open,false);
  copied=undefined;
  result = await scenario({native:async()=>{throw {name:'AbortError'};},clipboard:async text=>{copied=text;}});
  assert.equal(copied,undefined);
  assert.equal(result.get('share-status').textContent,'Отправка отменена.');
  result = await scenario({secure:false,clipboard:async()=>{throw Error('must not use clipboard on insecure HTTP');}});
  assert.equal(result.get('share-dialog').open,true);
  assert.equal(result.get('share-text').value,'Первый сегмент второй сегмент');
  result = await scenario({copy:false,clipboard:async()=>{throw Error('denied');}});
  assert.equal(result.get('share-text').selected,true);
  assert.match(result.get('share-status').textContent,/Скопируйте/);
  copied=undefined;
  await scenario({native:async()=>{throw {name:'DataError'};},clipboard:async text=>{copied=text;}});
  assert.equal(copied,'Первый сегмент второй сегмент');
  return '6 сценариев: Web Share, clipboard, отмена, HTTP LAN, отказ разрешения, ошибка отправки — OK';
}
