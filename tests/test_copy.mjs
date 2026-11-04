import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';

export async function runTests() {
  const code = await readFile(new URL('../app/static/copy.js', import.meta.url),'utf8');
  async function scenario({secure=true, clipboard, legacy=true, parts=[' Первый сегмент ','второй сегмент']}={}) {
    const button={disabled:false,focus(){},addEventListener(type,fn){this.click=fn;}};
    const status={textContent:''}, transcript={};
    let selected=false, temporary, removed=false;
    const document={getElementById:id=>({'copy-transcript':button,'copy-status':status,transcript}[id]),
      querySelectorAll:()=>parts.map(textContent=>({textContent})),
      createElement:()=>{temporary={style:{},select(){},setSelectionRange(){},remove(){removed=true;}};return temporary;},
      body:{appendChild(){}},execCommand:()=>legacy,
      createRange:()=>({selectNodeContents(){selected=true;}})};
    const window={isSecureContext:secure,getSelection:()=>({removeAllRanges(){},addRange(){}})};
    const navigator={clipboard:clipboard?{writeText:clipboard}:undefined,share(){throw Error('Share must never be called');}};
    vm.runInNewContext(code,{document,window,navigator});
    await button.click();
    assert.equal(button.disabled,false);
    return {status,selected,temporary,removed};
  }
  let copied;
  let result=await scenario({clipboard:async text=>{copied=text;}});
  assert.equal(copied,'Первый сегмент второй сегмент');
  assert.equal(result.status.textContent,'Текст скопирован.');
  assert.equal(result.temporary,undefined);
  result=await scenario({secure:false,clipboard:async()=>{throw Error('must not use on insecure HTTP');}});
  assert.equal(result.temporary.value,'Первый сегмент второй сегмент');
  assert.equal(result.removed,true);
  assert.equal(result.status.textContent,'Текст скопирован.');
  result=await scenario({clipboard:async()=>{throw Error('permission denied');}});
  assert.equal(result.removed,true);
  assert.equal(result.status.textContent,'Текст скопирован.');
  result=await scenario({legacy:false});
  assert.equal(result.selected,true);
  assert.match(result.status.textContent,/Ctrl\+C/);
  result=await scenario({parts:[]});
  assert.equal(result.status.textContent,'Транскрипт пока пуст.');
  return '5 сценариев копирования: Clipboard API, HTTP LAN, отказ разрешения, ручное выделение, пустой текст — OK';
}
