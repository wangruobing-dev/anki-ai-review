import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

from ai_review.adapters.reviewer import ReviewerController
from ai_review.ui.settings import DEFAULT_CONFIG, normalize_config, normalize_panel_layout


def test_panel_layout_defaults_and_bounds():
    assert normalize_config({})["panel_mode"] == "floating"
    assert normalize_config({})["panel_layout"] == DEFAULT_CONFIG["panel_layout"]
    layout = normalize_panel_layout({"x": 10.7, "y": -5, "width": 100, "height": 900, "opacity": 0.5})
    assert layout == {"x": 10, "y": DEFAULT_CONFIG["panel_layout"]["y"],
                      "width": DEFAULT_CONFIG["panel_layout"]["width"], "height": 900, "opacity": 0.5}
    assert normalize_panel_layout({"opacity": 0.05})["opacity"] == DEFAULT_CONFIG["panel_layout"]["opacity"]
    assert normalize_panel_layout({"x": True})["x"] == DEFAULT_CONFIG["panel_layout"]["x"]
    assert normalize_panel_layout(None) == DEFAULT_CONFIG["panel_layout"]
    assert normalize_config({"panel_mode": "sideways"})["panel_mode"] == "floating"
    assert normalize_config({"panel_mode": "bottom"})["panel_mode"] == "bottom"


def _controller(config=None):
    controller = ReviewerController.__new__(ReviewerController)
    controller.config = normalize_config(config or {})
    controller.addon_name = "ai_review"
    written = []
    controller.mw = SimpleNamespace(addonManager=SimpleNamespace(writeConfig=lambda name, value: written.append(value)))
    controller.session = SimpleNamespace(update_config=lambda value: None)
    controller.menu_action = None
    return controller, written


def test_layout_message_persists_bounded_geometry_only():
    controller, written = _controller({"panel_layout": {"x": 1, "y": 2, "width": 400, "height": 300, "opacity": 0.9}})
    controller._is_reviewer = lambda context: context == "reviewer"
    def reject_session_reset(config):
        raise AssertionError("Panel geometry must not reset the review session")

    controller.session.update_config = reject_session_reset
    message = "ai-review:layout:" + json.dumps({"x": 60, "y": 70, "width": 99999, "opacity": 0.4})
    assert controller.on_js_message((False, None), message, "reviewer") == (True, None)
    assert written[-1]["panel_layout"] == {"x": 60, "y": 70, "width": DEFAULT_CONFIG["panel_layout"]["width"],
                                          "height": 300, "opacity": 0.4}
    assert controller.config["panel_layout"]["x"] == 60
    before = len(written)
    assert controller.on_js_message((False, None), "ai-review:layout:{bad", "reviewer") == (True, None)
    assert controller.on_js_message((False, None), 'ai-review:layout:{"enabled": false}', "reviewer") == (True, None)
    assert controller.on_js_message((False, None), message, "other") == (False, None)
    assert len(written) == before


def test_webview_head_injects_initial_panel_layout():
    controller, _ = _controller({"panel_mode": "bottom", "panel_layout": {"x": 5, "y": 6, "width": 300, "height": 200, "opacity": 0.7}})
    controller._is_reviewer = lambda context: True
    controller.addon_id = "ai_review"
    content = SimpleNamespace(css=[], js=[], head="", body="")
    controller.on_webview_will_set_content(content, object())
    assert "window.AIReviewLayout=" in content.head
    payload = content.head.split("window.AIReviewLayout=")[1].split(";")[0]
    assert json.loads(payload) == {"mode": "bottom", "x": 5, "y": 6, "width": 300, "height": 200, "opacity": 0.7}
    assert 'id="ai-review-panel"' in content.body


def test_floating_layout_drag_resize_and_mode_switch_in_javascript():
    node = shutil.which("node")
    assert node, "Node.js is required"
    script = Path(__file__).resolve().parents[1] / "ai_review" / "web" / "reviewer.js"
    js = r"""
const fs = require('fs'), assert = require('assert');
function node() { return {hidden:false, checked:false, value:'', textContent:'', className:'', dataset:{}, children:[], handlers:{}, attrs:{}, style:{},
  replaceChildren(){this.children=[]}, append(...xs){this.children.push(...xs)},
  setAttribute(k,v){this.attrs[k]=v}, addEventListener(k,f){this.handlers[k]=f}, focus(){},
  get childElementCount(){return this.children.length}}; }
const selectors = ['[data-ai-answer]','[data-ai-learning]','[data-ai-status]','[data-ai-result]','[data-ai-action="retry"]','[data-ai-content]','[data-ai-action="toggle"]','[data-ai-action="enabled"]','[data-ai-label="title"]','[data-ai-label="enabled"]','[data-ai-action="submit"]','[data-ai-action="clear"]','.ai-review__header'];
const nodes = Object.fromEntries(selectors.map(s=>[s,node()]));
const panel=node(); panel.querySelector=s=>nodes[s]; panel.contains=()=>true;
const calls=[]; global.pycmd=x=>calls.push(x);
const docHandlers={};
global.window={AIReviewInitialExpanded:true, innerWidth:1000, innerHeight:800,
  AIReviewLayout:{mode:'floating',x:10,y:20,width:400,height:300,opacity:0.8}};
global.document={readyState:'complete',getElementById:()=>panel,createElement:()=>node(),
  addEventListener(k,f){docHandlers[k]=f}, removeEventListener(k){delete docHandlers[k]}};
eval(fs.readFileSync(process.argv[1],'utf8'));
const receive=window.AIReview.receive;
assert.equal(panel.attrs['data-ai-mode'],'floating');
assert.equal(panel.style.left,'10px'); assert.equal(panel.style.top,'20px');
assert.equal(panel.style.width,'400px'); assert.equal(panel.style.height,'300px');
assert.equal(panel.style.opacity,'0.8');
const header=nodes['.ai-review__header'];
const handle=panel.children.find(c=>c.className==='ai-review__resize');
assert(handle, 'resize corner was not created');
const point=(x,y)=>({isTrusted:true,clientX:x,clientY:y,target:{closest:()=>null},preventDefault(){}});
header.handlers.pointerdown(point(100,100));
docHandlers.pointermove({clientX:140,clientY:120});
assert.equal(panel.style.left,'50px'); assert.equal(panel.style.top,'40px');
docHandlers.pointerup();
let saved=JSON.parse(calls.at(-1).slice('ai-review:layout:'.length));
assert.equal(saved.x,50); assert.equal(saved.y,40); assert.equal(saved.opacity,0.8);
assert(!docHandlers.pointermove, 'move listener was not released');
handle.handlers.pointerdown(point(200,200));
docHandlers.pointermove({clientX:260,clientY:240});
assert.equal(panel.style.width,'460px'); assert.equal(panel.style.height,'340px');
docHandlers.pointerup();
saved=JSON.parse(calls.at(-1).slice('ai-review:layout:'.length));
assert.equal(saved.width,460); assert.equal(saved.height,340);
receive({status:'ready',card_id:1,session_id:'a',enabled:true,expanded:true,panel_mode:'bottom'});
assert.equal(panel.attrs['data-ai-mode'],'bottom'); assert.equal(panel.style.left,''); assert.equal(panel.style.height,'');
receive({status:'ready',card_id:2,session_id:'b',enabled:true,expanded:true,panel_mode:'floating',
  panel_layout:{x:5000,y:5000,width:5000,height:5000,opacity:0.01}});
assert.equal(panel.style.left,'880px'); assert.equal(panel.style.top,'740px');
assert.equal(panel.style.width,'1000px'); assert.equal(panel.style.height,'800px');
assert.equal(panel.style.opacity,'0.2');
const after=calls.length;
header.handlers.pointerdown({isTrusted:false,clientX:0,clientY:0,target:{closest:()=>null},preventDefault(){}});
assert(!docHandlers.pointermove); assert.equal(calls.length,after);
receive({status:'ready',card_id:3,session_id:'c',enabled:true,expanded:false,panel_mode:'floating'});
assert.equal(panel.style.height,'auto');
"""
    result = subprocess.run([node, "-e", js, str(script)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
