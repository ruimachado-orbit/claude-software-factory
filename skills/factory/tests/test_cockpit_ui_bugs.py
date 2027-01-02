"""Cockpit UI regressions: Promote wiring, Ideas collapse CSS, tag wrap, usage fmt."""
import json, os, pathlib, socket, subprocess, sys, tempfile, time, unittest, urllib.error, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
FACTORY = HERE.parent
sys.path.insert(0, HERE)
sys.path.insert(0, str(FACTORY))

import fixture
import board
import signals

# Shared Playwright install for browser tests in this module.
_PW_DIR = pathlib.Path(tempfile.gettempdir()) / "factory-playwright-node"
_PW_READY = False


def _ensure_playwright():
    global _PW_READY
    if _PW_READY and (_PW_DIR / "node_modules" / "playwright").is_dir():
        return True
    _PW_DIR.mkdir(parents=True, exist_ok=True)
    pkg = _PW_DIR / "package.json"
    if not pkg.exists():
        pkg.write_text('{"name":"factory-pw","private":true}\n', encoding="utf-8")
    install = subprocess.run(
        ["npm", "install", "playwright@1.66.1", "--no-save", "--no-fund", "--no-audit"],
        cwd=str(_PW_DIR), capture_output=True, text=True, timeout=300,
    )
    if install.returncode != 0:
        return False
    browsers = subprocess.run(
        ["npx", "playwright", "install", "chromium"],
        cwd=str(_PW_DIR), capture_output=True, text=True, timeout=300,
    )
    _PW_READY = browsers.returncode == 0
    return _PW_READY


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def call(url, headers=None, data=None, method=None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        body = e.read()
        e.close()
        return e.code, body


def run_pw_script(script_text, tmp_dir):
    if not _ensure_playwright():
        raise unittest.SkipTest("playwright not installable in this environment")
    path = pathlib.Path(tmp_dir) / "pw_script.js"
    path.write_text(script_text, encoding="utf-8")
    env = {**os.environ, "NODE_PATH": str(_PW_DIR / "node_modules")}
    return subprocess.run(
        ["node", str(path)],
        cwd=str(_PW_DIR), capture_output=True, text=True, timeout=120, env=env,
    )


class CockpitHtmlStatic(unittest.TestCase):
    def setUp(self):
        self.html = (FACTORY / "cockpit.html").read_text(encoding="utf-8")

    def test_tags_and_meta_wrap(self):
        self.assertIn("flex-wrap:wrap", self.html)
        self.assertNotIn(".kcard .kcard-meta{display:flex;flex-wrap:nowrap", self.html)
        self.assertIn("flex:0 0 auto", self.html)

    def test_ideas_collapsed_by_default_css(self):
        self.assertIn(".ideas-panel .ideas-body{display:none}", self.html)
        self.assertIn(".ideas-panel:not([open]) .ideas-body{display:none!important}", self.html)
        self.assertIn("querySelector('summary')?.addEventListener('click'", self.html)

    def test_promote_refreshes_state(self):
        self.assertIn("/api/signals/${id}/promote", self.html)
        self.assertIn("api('/api/state')", self.html)
        self.assertIn("S.board=S.board||{cards:[]}", self.html)

    def test_fmt_usage_helper(self):
        self.assertIn("const fmtUsage=", self.html)
        self.assertIn("cache ${big(cr)}", self.html)

    def test_shipping_column_and_tap_tokens(self):
        self.assertIn("{id:'shipping',label:'Shipping'}", self.html)
        self.assertIn("--tap:44px", self.html)
        self.assertIn("min-height:var(--tap)", self.html)
        self.assertIn('id="pluginVer">__VERSION__', self.html)
        self.assertNotIn("<footer class=\"plugin\">", self.html)
        self.assertIn("conf ${confPct(c)}", self.html)
        self.assertIn("hop ${esc(c.hop)}", self.html)
        self.assertIn("function plainPreview", self.html)
        self.assertIn("<code>--ship</code>", self.html)
        self.assertIn("Recent runs", self.html)
        self.assertIn("grid-auto-columns:min(85vw,calc(100vw - 72px))", self.html)
        self.assertIn("replaceAll('_',' ')", self.html)
        self.assertIn("[hidden]{display:none!important}", self.html)
        self.assertIn(".node,.ag{min-height:0", self.html)
        self.assertIn("Nothing running · ${shown}", self.html)
        self.assertNotIn("web tools denied ·", self.html)
        self.assertIn("n.id===mSel||(W>=640&&n.type==='project')", self.html)
        self.assertIn('id="mKeys"', self.html)
        self.assertIn("min-height:96px", self.html)
        self.assertIn("pr_open:['run','PR open']", self.html)
        self.assertIn("shipMeta(s.status)", self.html)
        self.assertIn("smokeLab(s)", self.html)
        self.assertIn("smoke not run", self.html)
        self.assertIn("minmax(4.5rem,28%)", self.html)
        self.assertIn("@media(max-width:1024px){.mem{grid-template-columns:minmax(0,1fr)", self.html)
        self.assertIn("launch':'launches'", self.html)
        self.assertIn("open ${openN===1?'item':'items'}", self.html)
        self.assertIn("shipped_rolled_back:['bad','Shipped · rolled back']", self.html)
        self.assertIn("kcard-chips", self.html)
        self.assertIn(".fl{min-width:0}", self.html)
        self.assertIn("#runs table{width:100%;min-width:0}", self.html)
        self.assertIn("#runs table.stack-phone tr:first-child{display:none}", self.html)
        self.assertIn("i===stopAt?' stop':done[i]?' past'", self.html)
        self.assertIn("i===stopAt?'stopped here'", self.html)
        self.assertIn("#attention .item{flex-wrap:nowrap", self.html)
        self.assertIn(".item>div:first-child{flex:1 1 auto;min-width:0}", self.html)
        self.assertIn(".stg-name{display:none}", self.html)
        self.assertIn("grid-auto-columns:min(348px,calc(100vw - 140px))", self.html)
        self.assertIn("function fitKanban", self.html)
        self.assertIn(">Divergence</th>", self.html)
        self.assertIn("@media(max-width:900px)", self.html)
        self.assertIn(".fh{display:none}", self.html)
        self.assertIn("grid-template-columns:1fr 1fr", self.html)
        self.assertIn('class="nowrap"', self.html)
        self.assertIn("verifyLabels", self.html)
        self.assertIn("slots.find(s=>s.clear)||slots.find(s=>!boxes.some(b=>hit(s.box,b)))||slots[0]", self.html)
        self.assertIn(".board-layout.ideas-open{grid-template-columns:minmax(260px,320px)", self.html)
        self.assertIn(".pill{display:inline-block;border-radius:999px;padding:1px 9px;font-size:12px;border:1px solid var(--line);white-space:nowrap}", self.html)
        self.assertIn('data-label="Status"', self.html)
        self.assertIn("Swipe sideways to see every stage.", self.html)


class PromoteBrowserTest(unittest.TestCase):
    """Real browser click on Promote moves the card (Playwright)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.paths = fixture.build(cls.tmp.name)
        os.environ["FACTORY_HOME"] = str(cls.paths["home"])
        board.HOME = pathlib.Path(cls.paths["home"])
        board.BOARD = board.HOME / "board"
        board.IDEAS = board.BOARD / "ideas"
        board.CARDS = board.BOARD / "cards"
        signals.HOME = board.HOME
        signals.SIGNALS_HOME = board.HOME / "signals"
        signals.DISMISSED = signals.SIGNALS_HOME / "dismissed.json"
        signals.RUN_LOGS = signals.SIGNALS_HOME / "runs"
        cls.port = free_port()
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(cls.paths["base"] / "fakehome"),
            "CLAUDE_CONFIG_DIR": str(cls.paths["claude"]),
            "FACTORY_HOME": str(cls.paths["home"]),
            "FACTORY_PORT": str(cls.port),
        }
        cls.proc = subprocess.Popen(
            [sys.executable, "-B", str(FACTORY / "cockpit.py"), "--serve"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(80):
            try:
                if call(cls.base + "/ping")[1] == b'"factory-cockpit"':
                    break
            except OSError:
                pass
            time.sleep(0.1)
        else:
            err = cls.proc.stderr.read().decode()
            cls.proc.terminate()
            raise RuntimeError("cockpit did not start: " + err)
        call(cls.base + "/api/state")
        cls.token = (cls.paths["home"] / "cockpit.token").read_text().strip()

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=5)
        cls.proc.stderr.close()
        cls.tmp.cleanup()

    def test_promote_button_in_browser(self):
        work = self.paths["work"]
        card = signals.propose_signal_card({
            "title": "Click Promote",
            "summary": "Must move on click",
            "evidence": ["https://github.com/example/click-promote"],
            "confidence": 0.7,
            "type": "feature",
            "source": "web",
            "constitutionArticles": ["2.4"],
            "fingerprint": "fp-click-promote",
            "hop": 0,
            "hopPath": ["seed:kw"],
            "routine": "default",
        }, work, routine_name="default")
        script = f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const browser = await chromium.launch({{ headless: true }});
  const page = await browser.newPage({{ viewport: {{ width: 1280, height: 800 }} }});
  await page.goto('{self.base}/#{self.token}', {{ waitUntil: 'networkidle' }});
  await page.click('[data-view="board"]');
  await page.waitForSelector('[data-card="{card["id"]}"]', {{ timeout: 15000 }});
  await page.click('[data-sig-promote="{card["id"]}"]');
  await page.waitForTimeout(1200);
  const inTodo = await page.locator('[data-col="todo"] [data-card="{card["id"]}"]').count();
  // Sheet path
  const card2 = await page.evaluate(async () => {{
    // reopen if needed — create via second promote from sheet not required if card moved
    return inTodo;
  }});
  console.log(JSON.stringify({{ inTodo, card2 }}));
  await browser.close();
  process.exit(inTodo >= 1 ? 0 : 2);
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
        # Fix: inTodo is not in page.evaluate scope — simplify script
        script = f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const browser = await chromium.launch({{ headless: true }});
  const page = await browser.newPage({{ viewport: {{ width: 1280, height: 800 }} }});
  await page.goto('{self.base}/#{self.token}', {{ waitUntil: 'networkidle' }});
  await page.click('[data-view="board"]');
  await page.waitForSelector('[data-card="{card["id"]}"]', {{ timeout: 15000 }});
  await page.click('[data-sig-promote="{card["id"]}"]');
  await page.waitForFunction(() => {{
    return document.querySelector('[data-col="todo"] [data-card="{card["id"]}"]');
  }}, null, {{ timeout: 10000 }});
  const inTodo = await page.locator('[data-col="todo"] [data-card="{card["id"]}"]').count();
  console.log(JSON.stringify({{ inTodo }}));
  await browser.close();
  process.exit(inTodo >= 1 ? 0 : 2);
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
        done = run_pw_script(script, self.tmp.name)
        if done.returncode != 0:
            self.fail(f"browser promote failed: rc={done.returncode}\nstdout={done.stdout}\nstderr={done.stderr}")
        stored = board.get_card(card["id"])
        self.assertEqual(stored["column"], "todo")

    def test_promote_from_sheet(self):
        work = self.paths["work"]
        card = signals.propose_signal_card({
            "title": "Sheet Promote",
            "summary": "Sheet button must move card",
            "evidence": ["https://github.com/example/sheet-promote"],
            "confidence": 0.6,
            "type": "improvement",
            "source": "web",
            "constitutionArticles": ["2.4"],
            "fingerprint": "fp-sheet-promote",
            "hop": 1,
            "hopPath": ["seed:t", "link:u"],
            "routine": "default",
        }, work, routine_name="default")
        script = f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const browser = await chromium.launch({{ headless: true }});
  const page = await browser.newPage({{ viewport: {{ width: 390, height: 844 }} }});
  await page.goto('{self.base}/#{self.token}', {{ waitUntil: 'networkidle' }});
  await page.click('[data-view="board"]');
  await page.waitForSelector('[data-card="{card["id"]}"]', {{ timeout: 15000 }});
  await page.click('[data-card="{card["id"]}"]');
  await page.waitForSelector('#card-sheet:not([hidden])');
  await page.click('#sheetActions [data-sig-promote="{card["id"]}"]');
  await page.waitForFunction(() => {{
    return document.querySelector('[data-col="todo"] [data-card="{card["id"]}"]');
  }}, null, {{ timeout: 10000 }});
  const sheetHidden = await page.evaluate(() => document.getElementById('card-sheet').hidden);
  const inTodo = await page.locator('[data-col="todo"] [data-card="{card["id"]}"]').count();
  console.log(JSON.stringify({{ inTodo, sheetHidden }}));
  await browser.close();
  process.exit(inTodo >= 1 && sheetHidden ? 0 : 2);
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
        done = run_pw_script(script, self.tmp.name)
        if done.returncode != 0:
            self.fail(f"sheet promote failed: {done.stdout}\n{done.stderr}")
        self.assertEqual(board.get_card(card["id"])["column"], "todo")


class MobileIdeasCollapsedBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.paths = fixture.build(cls.tmp.name)
        cls.port = free_port()
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(cls.paths["base"] / "fakehome"),
            "CLAUDE_CONFIG_DIR": str(cls.paths["claude"]),
            "FACTORY_HOME": str(cls.paths["home"]),
            "FACTORY_PORT": str(cls.port),
        }
        cls.proc = subprocess.Popen(
            [sys.executable, "-B", str(FACTORY / "cockpit.py"), "--serve"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(80):
            try:
                if call(cls.base + "/ping")[1] == b'"factory-cockpit"':
                    break
            except OSError:
                pass
            time.sleep(0.1)
        else:
            cls.proc.terminate()
            raise RuntimeError("cockpit did not start")
        call(cls.base + "/api/state")
        cls.token = (cls.paths["home"] / "cockpit.token").read_text().strip()

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=5)
        cls.proc.stderr.close()
        cls.tmp.cleanup()

    def test_ideas_closed_on_390px(self):
        script = f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const browser = await chromium.launch({{ headless: true }});
  const page = await browser.newPage({{ viewport: {{ width: 390, height: 844 }} }});
  await page.goto('{self.base}/#{self.token}', {{ waitUntil: 'networkidle' }});
  await page.click('[data-view="board"]');
  await page.waitForSelector('#ideasPanel');
  await page.waitForTimeout(600);
  const open = await page.evaluate(() => document.getElementById('ideasPanel').open);
  const bodyDisplay = await page.evaluate(() => getComputedStyle(document.querySelector('#ideasPanel .ideas-body')).display);
  console.log(JSON.stringify({{ open, bodyDisplay }}));
  await browser.close();
  process.exit((!open && bodyDisplay === 'none') ? 0 : 2);
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
        done = run_pw_script(script, self.tmp.name)
        if done.returncode != 0:
            self.fail(f"ideas collapse failed: {done.stdout}\n{done.stderr}")


if __name__ == "__main__":
    unittest.main()
