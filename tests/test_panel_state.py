import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

from ai_review.adapters.reviewer import ReviewerController


def test_button_hook_rejects_stale_card_and_other_reviewer():
    controller = ReviewerController.__new__(ReviewerController)
    controller.reviewer = object()
    controller.session = SimpleNamespace(session_id="current", card_id=2)
    controller.rating_button_count = None
    received = []
    controller._render_state = received.append
    buttons = ((1, "Again"), (3, "Good"))
    assert controller.on_answer_buttons(buttons, controller.reviewer, SimpleNamespace(id=1)) is buttons
    assert controller.on_answer_buttons(buttons, object(), SimpleNamespace(id=2)) is buttons
    assert controller.rating_button_count is None and received == []
    assert controller.on_answer_buttons(buttons, controller.reviewer, SimpleNamespace(id=2)) is buttons
    assert controller.rating_button_count == 2 and received == [{"status": "rating_buttons"}]


def test_clear_invalidates_session_for_current_reviewer():
    controller = ReviewerController.__new__(ReviewerController)
    controller._is_reviewer = lambda context: context == "reviewer"
    updated = []
    controller.config = {"enabled": True}
    controller.session = SimpleNamespace(update_config=updated.append)
    assert controller.on_js_message((False, None), "ai-review:clear", "other") == (False, None)
    assert controller.on_js_message((False, None), "ai-review:clear", "reviewer") == (True, None)
    assert updated == [controller.config]


def test_panel_state_in_javascript():
    node = shutil.which("node")
    assert node, "Node.js is required"
    script = Path(__file__).resolve().parents[1] / "ai_review" / "web" / "reviewer.js"
    js = r"""
const fs = require('fs'), assert = require('assert');
function node() { return {hidden:false, checked:false, value:'', textContent:'', className:'', dataset:{}, children:[], handlers:{}, attrs:{},
  replaceChildren(){this.children=[]}, append(...xs){this.children.push(...xs)},
  setAttribute(k,v){this.attrs[k]=v}, addEventListener(k,f){this.handlers[k]=f}, focus(){},blur(){},
  get childElementCount(){return this.children.length}}; }
const selectors = ['[data-ai-answer]','[data-ai-learning]','[data-ai-status]','[data-ai-result]', '[data-ai-action="retry"]', '[data-ai-content]', '[data-ai-action="toggle"]', '[data-ai-action="enabled"]', '[data-ai-label="title"]', '[data-ai-label="enabled"]', '[data-ai-action="submit"]', '[data-ai-action="clear"]'];
const nodes = Object.fromEntries(selectors.map(s=>[s,node()]));
const panel=node(); panel.querySelector=s=>nodes[s]; panel.contains=()=>true;
const calls=[]; global.pycmd=x=>calls.push(x); global.window={AIReviewInitialExpanded:false};
global.document={readyState:'complete',getElementById:()=>panel,addEventListener(k,f){this[k]=f},createElement:()=>node()};
eval(fs.readFileSync(process.argv[1],'utf8'));
const receive=window.AIReview.receive, content=nodes['[data-ai-content]'], box=nodes['[data-ai-result]'], answer=nodes['[data-ai-answer]'], toggle=nodes['[data-ai-action="toggle"]'], retry=nodes['[data-ai-action="retry"]'];
function click(action, trusted=true){panel.handlers.click({isTrusted:trusted,target:{closest:()=>({dataset:{aiAction:action}})}})}
receive({status:'ready',card_id:1,session_id:'a',expanded:false,enabled:true,rating_button_count:null});
const voice=window.AIReview.voice;
answer.value='old';
voice('a','one','start');
voice('a','one','partial','draft');
assert.equal(answer.value,'draft'); assert.equal(calls.length,0);
voice('a','one','cancel');
assert.equal(answer.value,'old');
voice('a','one','final','late',true); assert.equal(calls.length,0);
voice('a','two','start');
voice('a','two','final','edit me',false);
assert.equal(answer.value,'edit me'); assert.equal(calls.length,0);
voice('a','three','start');
voice('a','three','final','spoken',true);
voice('a','three','final','duplicate',true);
assert.equal(calls.length,1); assert(calls.pop().includes('spoken'));
voice('a','four','start');
answer.value='manual'; answer.handlers.input();
voice('a','four','final','ignored',true); assert.equal(answer.value,'manual');
assert.equal(calls.pop(),'ai-review:voice-cancel');
voice('a','five','start');
receive({status:'ready',card_id:2,session_id:'b',expanded:false,enabled:true});
voice('a','five','final','late',true); assert.equal(calls.length,0);
receive({status:'ready',card_id:1,session_id:'a',expanded:false,enabled:true});
assert(content.hidden); click('toggle'); assert(!content.hidden); assert.equal(toggle.attrs['aria-expanded'],'true');
answer.value='A'; click('submit'); assert(calls.at(-1).startsWith('ai-review:submit:'));
receive({status:'loading',expanded:false,rating_button_count:null}); assert(!content.hidden);
receive({status:'complete',locale:{rating_3:'良好',correctness_correct:'正确'},expanded:false,show_explanation:true,show_missing:true,rating_button_count:null,result:{rating:3,correctness:'correct',explanation:'<img onerror=alert(1)>',missing_points:['<b>unsafe</b>'],incorrect_points:[]}});
assert.equal(nodes['[data-ai-status]'].textContent, '');
assert.equal(box.children[0].textContent, '良好 · 3/4  |  正确');
assert(!content.hidden); assert(!box.hidden); assert(box.children.some(x=>x.textContent==='<img onerror=alert(1)>'));
assert(box.children.some(x=>x.children && x.children.some(y=>y.textContent==='<b>unsafe</b>')));
receive({status:'rating_buttons',expanded:false,rating_button_count:2});
assert.equal(box.children.filter(x=>x.className==='ai-review__rating-hint').length,1);
receive({status:'rating_buttons',expanded:false,rating_button_count:2});
assert.equal(box.children.filter(x=>x.className==='ai-review__rating-hint').length,1);
receive({status:'rating_buttons',rating_button_count:4}); assert.equal(box.children.filter(x=>x.className==='ai-review__rating-hint').length,0);
answer.value='B'; answer.handlers.input(); assert(box.hidden);
click('submit'); assert(calls.at(-1).includes('"answer":"B"'));
receive({status:'complete',result:{rating:4,elapsed_ms:966,total_tokens:689}});
assert(!box.hidden);
assert(!box.children.some(x=>/966|689/.test(x.textContent)));
answer.value='C'; click('retry'); assert(calls.at(-1).includes('"answer":"C"'));
answer.value='D'; answer.handlers.input();
receive({status:'complete',result:{rating:1}}); assert(box.hidden);
click('clear'); assert.equal(answer.value,''); assert(box.hidden && retry.hidden); assert.equal(calls.at(-1),'ai-review:clear');
receive({status:'ready',card_id:2,session_id:'b',enabled:true,expanded:false,rating_button_count:null});
assert(content.hidden && box.hidden); receive({status:'rating_buttons',rating_button_count:2}); assert(box.hidden);
receive({status:'ready',card_id:2,session_id:'c',enabled:false,expanded:true,rating_button_count:null});
assert(content.hidden); const n=calls.length; answer.value='A'; click('submit'); click('toggle'); assert.equal(calls.length,n); assert(content.hidden);
click('submit',false); assert.equal(calls.length,n);
const enabled=nodes['[data-ai-action=\"enabled\"]']; enabled.checked=true; enabled.handlers.change({isTrusted:true}); assert.equal(calls.at(-1),'ai-review:toggle:1');
receive({status:'ready',card_id:3,session_id:'d',enabled:true,enter_flip:true,auto_rate:true});
const key={target:answer,key:'Enter',ctrlKey:false,altKey:false,shiftKey:false,metaKey:false,
  isTrusted:true,preventDefault(){},stopImmediatePropagation(){}};
const count=calls.length;
document.keydown(key);
answer.value="hello";
for (const extra of [{shiftKey:true},{repeat:true},{isComposing:true},{keyCode:229},{isTrusted:false}])
  document.keydown({...key,...extra});
assert.equal(calls.length,count);
document.keydown(key);
assert(calls.at(-1).startsWith("ai-review:enter:"));
answer.handlers.input();
assert.equal(calls.at(-1),"ai-review:stop-rating");
receive({status:'ready',enter_flip:false,auto_rate:true});
document.keydown(key);
assert(calls.at(-1).startsWith("ai-review:submit:"));
click('submit');
assert(calls.at(-1).startsWith("ai-review:submit:"));
receive({status:'ready',enter_flip:false,auto_rate:false});
const old=calls.length;
document.keydown(key);
assert.equal(calls.length,old);
document.keydown({...key,ctrlKey:true});
assert(calls.at(-1).startsWith("ai-review:submit:"));
const after=calls.length; enabled.handlers.change({isTrusted:false}); assert.equal(calls.length,after);
"""
    result = subprocess.run([node, "-e", js, str(script)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_new_question_clears_previous_button_count_before_state_is_emitted():
    controller = ReviewerController.__new__(ReviewerController)
    controller.reviewer = object()
    controller.mw = SimpleNamespace(reviewer=object())
    controller.rating_button_count = 2
    seen = []
    controller.session = SimpleNamespace(show_question=lambda card: seen.append(controller.rating_button_count))
    controller.on_question(SimpleNamespace(id=22))
    assert seen == [None]
    assert controller.reviewer is controller.mw.reviewer
