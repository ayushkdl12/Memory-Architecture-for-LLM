// Run against a local Next build with Playwright installed. All API data are synthetic.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");

async function check(browser, width) {
  const page = await browser.newPage({viewport:{width, height:850}, reducedMotion:"reduce"});
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  const atoms = ["FACT","GOAL","FACT"].map((memory_type,i)=>({
    memory_type, memory_id:String(i), category:i===1?"personal":"work",
    value:["Seattle","Learn piano","Archive"][i], subject:"User", attribute:"item",
    is_confirmed:i!==1, is_active:i!==2, retention_status:i===2?"ARCHIVED":"ACTIVE", access_count:i,
    created_at:"2025-06-16", valid_from:"2025-06-16", priority:i===1?"HIGH":"MEDIUM"
  }));
  await page.route("**/api/**", async route => {
    const req=route.request(), path=new URL(req.url()).pathname.slice(4);
    const data={
      "/sessions":[{session_id:"1", title:"Study plans"}],
      "/sessions/1":{messages:[{role:"user",content:"Piano lessons"},{role:"assistant",content:"Try piano today."}]},
      "/memory/summary":{active_atoms:2,total_atoms:3,archived_atoms:1,total_sessions:1,retrieval_count:0,retention_count:0},
      "/memory/atoms":atoms, "/settings":{custom_instructions:""},
      "/documents":[{doc_id:"d",filename:"Study guide.txt",char_count:24}]
    };
    if (path==="/memory/atoms/1") Object.assign(atoms[1],req.postDataJSON());
    if (path==="/documents/d/study") {
      const format=req.postDataJSON().quiz_type;
      data[path]={filename:"Study guide.txt",items:[{
        question:"What colour?",answer:format==="true or false"?"True":"Blue",
        quote:"The sky is blue.",passage:1,choices:format==="multiple choice"?["Blue","Green","Orange","Red"]:[]
      }]};
    }
    await route.fulfill({json:data[path] || []});
  });
  const click=name=>page.getByRole("button",{name,exact:true}).click();
  async function visit(path) {
    await page.goto((process.env.PREVIEW_URL || "http://127.0.0.1:3107")+path);
    await page.waitForLoadState("networkidle");
    const overflow=await page.locator("main").evaluate(m=>m.scrollWidth-m.clientWidth);
    assert.ok(overflow<=1,path+" overflow "+overflow);
    if (process.env.SHOTS) await page.screenshot({path:process.env.SHOTS+"/"+(path.slice(1)||"chat")+width+".png"});
  }
  async function download(name,text) {
    const [file]=await Promise.all([page.waitForEvent("download"),click(name)]);
    assert.ok((await fs.readFile(await file.path(),"utf8")).includes(text));
    await file.delete();
  }
  await visit("/");
  await click("Find");
  await page.getByLabel("Find in conversation").fill("piano");
  await page.getByText("1 / 2",{exact:true}).waitFor();
  await click("Next match");
  assert.match(await page.locator('[data-match="true"]').innerText(),/Try piano/);
  await click("Close");
  await download("Export","Piano lessons");
  await visit("/dashboard");
  await click("Unconfirmed only");
  await page.getByText("1 of 2",{exact:true}).waitFor();
  await click("Reset filters");
  await page.locator(".breakdown button").filter({hasText:"goal"}).click();
  await page.getByText("1 of 2",{exact:true}).waitFor();
  await page.getByTitle("Pin atom",{exact:true}).click();
  await page.getByTitle("Unpin atom",{exact:true}).waitFor();
  await click("Pinned");
  await page.getByText("1 of 1",{exact:true}).waitFor();
  await click("Archived");
  assert.doesNotMatch(await page.locator("main").innerText(),/Deletes in|Auto-delete/);
  await click("Active Atoms");
  await page.getByLabel("Search memories").fill("Seattle");
  await page.getByText("1 of 2",{exact:true}).waitFor();
  await click("Reset filters");
  await page.getByLabel("Category",{exact:true}).selectOption("personal");
  await page.getByText("1 of 2",{exact:true}).waitFor();
  await visit("/documents");
  await click("Quiz");
  for (const format of ["short answer","multiple choice","true or false"]) {
    await page.getByLabel("Quiz format").selectOption(format);
    await click("Generate quiz");
    await page.getByText("Start over").waitFor();
    assert.equal(await page.locator("blockquote").count(),0);
    if (format==="short answer") await page.getByLabel("Answer 1").fill("blue");
    else await page.getByLabel(format==="multiple choice"?"Blue":"True",{exact:true}).check();
    await click("Check answer");
    await page.getByText("1 of 1 checked · 1 correct").waitFor();
    await page.locator("blockquote").waitFor();
    await download("Export with answers","The sky is blue.");
    await click("Start over");
    await page.getByText("0 of 1 checked · 0 correct").waitFor();
  }
  assert.deepEqual(errors,[]);
  console.log("Passed",width);
  await page.close();
}
(async()=>{
  const browser=await chromium.launch({channel:process.env.BROWSER_CHANNEL});
  try { for(const width of [1366,390]) await check(browser,width); }
  finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
