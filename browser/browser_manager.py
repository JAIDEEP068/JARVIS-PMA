import os
from playwright.async_api import async_playwright


class BrowserManager:
    def __init__(self):
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
        self.task_state = None
        self.task_id_counter = 0

    async def launch(self):
        if self.browser:
            try:
                # validate connection
                _ = self.browser.is_connected()
                if self.page:
                    await self.page.title()
                return {"success": True, "status": "already running"}
            except Exception:
                await self.close()
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(headless=False)
        self.context = await self.browser.new_context()
        self.page = await self.context.new_page()
        return {"success": True, "status": "launched"}

    async def close(self):
        try:
            if self.browser:
                await self.browser.close()
        except Exception:
            pass
        try:
            if self.playwright:
                await self.playwright.stop()
        except Exception:
            pass
        self.browser = None
        self.playwright = None
        self.page = None
        self.context = None
        return {"success": True}

    async     def _challenge(self, url, title, text):
        blob = f"{url} {title} {text}".lower()
        keys = ["captcha", "sorry", "unusual traffic", "verify you are human", "access denied", "bot verification", "challenge"]
        return any(k in blob for k in keys)
        if not self.browser or not self.page:
            return {"running": False, "url": None, "title": None}
        try:
            return {"running": self.browser.is_connected(), "url": self.page.url, "title": await self.page.title()}
        except Exception:
            await self.close()
            return {"running": False, "url": None, "title": None}

    async def new_tab(self, url=None):
        if not self.context:
            await self.launch()
        page = await self.context.new_page()
        if url:
            await page.goto(url)
        self.page = page
        return {"success": True, "url": page.url}

    async def navigate(self, url):
        if not self.page:
            await self.launch()
        if url.startswith(("javascript:", "file:", "data:")):
            return {"success": False, "error": "Blocked URL scheme"}
        try:
            await self.page.goto(url, timeout=30000)
            title = await self.page.title()
            snippet = (await self.page.inner_text("body"))[:500]
            if self._challenge(self.page.url, title, snippet):
                self.task_state = {"status": "WAITING_FOR_USER_VERIFICATION", "url": self.page.url, "page": self.page}
                return {"success": False, "error": "Human verification required", "url": self.page.url, "title": title, "challenge": True}
            return {"success": True, "url": self.page.url, "title": title}
        except Exception as e:
            await self.close()
            return {"success": False, "error": str(e)}
            await self.close()
            return {"success": False, "error": str(e)}

    async def read_text(self, section=None):
        if not self.page:
            return {"success": False, "error": "No page"}
        title = await self.page.title()
        url = self.page.url
        snippet = (await self.page.inner_text("body"))[:1000]
        if self._challenge(url, title, snippet):
            self.task_state = {"status": "WAITING_FOR_USER_VERIFICATION", "url": url, "page": self.page}
            return {"success": False, "error": "Human verification required", "url": url, "title": title, "challenge": True}
        if section:
            paras = await self.page.evaluate("""(sectionName) => {
                const hs = Array.from(document.querySelectorAll('h1,h2,h3,h4'));
                const h = hs.find(x => x.innerText.toLowerCase().includes(sectionName.toLowerCase()));
                if (!h) return [];
                const out = [];
                let node = (h.parentElement && h.parentElement.nextSibling) ? h.parentElement.nextSibling : h.nextSibling;
                while (node) {
                    if (node.nodeType === 1) {
                        if (node.classList && node.classList.contains('mw-heading')) break;
                        if (/^H[1-4]$/.test(node.tagName)) break;
                        if (node.tagName === 'P') {
                            const t = (node.innerText || '').trim();
                            if (t) out.push(t);
                        } else if (node.querySelectorAll) {
                            const ps = Array.from(node.querySelectorAll('p'));
                            for (const pp of ps) {
                                const t = (pp.innerText || '').trim();
                                if (t) out.push(t);
                            }
                        }
                    }
                    node = node.nextSibling;
                    if (out.length >= 2) break;
                }
                return out.slice(0,2);
            }""", section)
            text = "\n\n".join(paras)
            if not text:
                paras = await self.page.evaluate("""() => {
                    const ps = Array.from(document.querySelectorAll('#mw-content-text .mw-parser-output > p'));
                    return ps.map(p => (p.innerText||'').trim()).filter(Boolean).slice(0,2);
                }""")
                text = "\n\n".join(paras)
            if not text:
                try:
                    text = (await self.page.inner_text("main"))[:2000]
                except Exception:
                    text = (await self.page.inner_text("body"))[:2000]
            return {"success": True, "url": url, "title": title, "section": section, "text": text}
        text = await self.page.inner_text("body")
        return {"success": True, "url": url, "title": title, "text": text[:2000]}

    async def resume_verification(self):
        if not self.task_state:
            return {"success": False, "error": "No pending verification task"}
        page = self.task_state.get("page")
        if not page or page.is_closed():
            self.task_state["status"] = "FAILED"
            return {"success": False, "error": "Browser page closed", "status": "FAILED"}
        try:
            url = page.url
            title = await page.title()
            text = (await page.inner_text("body"))[:500]
            if self._challenge(url, title, text):
                self.task_state["status"] = "WAITING_FOR_USER_VERIFICATION"
                return {"success": False, "error": "Verification still required", "status": "WAITING_FOR_USER_VERIFICATION", "url": url, "title": title}
            self.task_state["status"] = "READY_TO_RESUME"
            return {"success": True, "status": "READY_TO_RESUME", "url": url, "title": title}
        except Exception as e:
            self.task_state["status"] = "FAILED"
            return {"success": False, "error": str(e), "status": "FAILED"}

    async def screenshot(self, path):
        if not self.page:
            return {"success": False, "error": "No page"}
        await self.page.screenshot(path=path)
        return {"success": True, "path": path}
