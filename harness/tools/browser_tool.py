"""Playwright 浏览器工具 — 6 个动作 + 会话管理

动作列表：
  browser_navigate  — 导航到 URL
  browser_click     — 点击元素
  browser_type      — 输入文本
  browser_screenshot — 截图
  browser_get_text  — 获取元素文本
  browser_wait      — 等待元素或 URL

会话管理：
  BrowserSession 单例，首次调用时懒初始化 Chromium，
  同一对话内跨 tool_call 复用，对话结束后关闭。
"""

from __future__ import annotations

import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Optional


class BrowserSession:
    """Playwright 浏览器会话管理（单例）"""

    _instance: Optional[BrowserSession] = None
    _playwright = None
    _browser = None
    _context = None
    _page = None

    @classmethod
    def get(cls) -> BrowserSession:
        """获取或创建浏览器会话"""
        if cls._instance is None:
            cls._instance = cls()
            cls._instance._init_browser()
        return cls._instance

    @classmethod
    def close(cls) -> None:
        """关闭浏览器会话并清理资源"""
        if cls._instance is not None:
            try:
                if cls._page:
                    cls._page.close()
                if cls._context:
                    cls._context.close()
                if cls._browser:
                    cls._browser.close()
                if cls._playwright:
                    cls._playwright.stop()
            except Exception:
                pass
            finally:
                cls._instance = None
                cls._playwright = None
                cls._browser = None
                cls._context = None
                cls._page = None

    @classmethod
    def is_active(cls) -> bool:
        """检查浏览器会话是否活跃"""
        return cls._instance is not None and cls._page is not None

    def _init_browser(self) -> None:
        """初始化 Playwright + Chromium"""
        from playwright.sync_api import sync_playwright

        headless = os.environ.get("HARNESS_BROWSER_HEADLESS", "false").lower() == "true"

        BrowserSession._playwright = sync_playwright().start()
        BrowserSession._browser = BrowserSession._playwright.chromium.launch(
            headless=headless,
        )
        BrowserSession._context = BrowserSession._browser.new_context(
            viewport={"width": 1280, "height": 800},
            locale="zh-CN",
        )
        BrowserSession._page = BrowserSession._context.new_page()

    @property
    def page(self):
        """返回当前 Page 对象"""
        return BrowserSession._page


# ---------------------------------------------------------------------------
# Selector 解析
# ---------------------------------------------------------------------------

def _resolve_locator(page, selector: str):
    """将统一 selector 字符串解析为 Playwright Locator

    支持格式：
      text=按钮文字        → page.get_by_text("按钮文字")
      role=button[name=提交] → page.get_by_role("button", name="提交")
      placeholder=请输入    → page.get_by_placeholder("请输入")
      label=用户名         → page.get_by_label("用户名")
      testid=login-btn     → page.get_by_test_id("login-btn")
      #id / .class / css   → page.locator(css_selector)
    """
    if selector.startswith("text="):
        return page.get_by_text(selector[5:])

    if selector.startswith("role="):
        # role=button[name=提交]
        m = re.match(r"role=(\w+)\[name=(.+)\]", selector)
        if m:
            return page.get_by_role(m.group(1), name=m.group(2))
        return page.get_by_role(selector[5:])

    if selector.startswith("placeholder="):
        return page.get_by_placeholder(selector[12:])

    if selector.startswith("label="):
        return page.get_by_label(selector[6:])

    if selector.startswith("testid="):
        return page.get_by_test_id(selector[7:])

    # 兜底：CSS 选择器
    return page.locator(selector)


# ---------------------------------------------------------------------------
# 截图路径管理
# ---------------------------------------------------------------------------

def _screenshot_path(name: Optional[str] = None) -> Path:
    """生成截图保存路径"""
    base_dir = os.environ.get("HARNESS_SCREENSHOT_DIR", ".")
    date_dir = Path(base_dir) / "screenshots" / datetime.now().strftime("%Y-%m-%d")
    date_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%H%M%S")
    filename = f"{name}_{timestamp}.png" if name else f"screenshot_{timestamp}.png"
    return date_dir / filename


# ---------------------------------------------------------------------------
# 6 个浏览器动作
# ---------------------------------------------------------------------------

def browser_navigate(url: str) -> str:
    """导航到指定 URL，返回页面标题和最终 URL"""
    try:
        session = BrowserSession.get()
        page = session.page
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_load_state("networkidle", timeout=15000)
        title = page.title()
        final_url = page.url
        return f"已导航到: {final_url}\n标题: {title}"
    except Exception as e:
        return f"导航失败: {e}"


def browser_click(selector: str, timeout: int = 10000) -> str:
    """点击指定元素"""
    try:
        session = BrowserSession.get()
        page = session.page
        locator = _resolve_locator(page, selector)
        locator.click(timeout=timeout)
        # 等待可能的导航或动态内容
        page.wait_for_load_state("domcontentloaded", timeout=5000)
        return f"已点击: {selector}"
    except Exception as e:
        return f"点击失败 [{selector}]: {e}"


def browser_type(selector: str, text: str, clear: bool = True) -> str:
    """在指定元素中输入文本"""
    try:
        session = BrowserSession.get()
        page = session.page
        locator = _resolve_locator(page, selector)
        if clear:
            locator.clear(timeout=5000)
        locator.fill(text, timeout=10000)
        return f"已输入: '{text}' → {selector}"
    except Exception as e:
        return f"输入失败 [{selector}]: {e}"


def browser_screenshot(name: Optional[str] = None, full_page: bool = False) -> str:
    """截取页面截图，返回文件路径"""
    try:
        session = BrowserSession.get()
        page = session.page
        path = _screenshot_path(name)
        page.screenshot(path=str(path), full_page=full_page)
        return f"截图已保存: {path}"
    except Exception as e:
        return f"截图失败: {e}"


def browser_get_text(selector: str, timeout: int = 10000) -> str:
    """获取指定元素的文本内容"""
    try:
        session = BrowserSession.get()
        page = session.page
        locator = _resolve_locator(page, selector)
        text = locator.text_content(timeout=timeout)
        return text if text is not None else "(空)"
    except Exception as e:
        return f"获取文本失败 [{selector}]: {e}"


def browser_wait(
    selector: Optional[str] = None,
    url: Optional[str] = None,
    timeout: int = 15000,
) -> str:
    """等待元素出现或 URL 变化"""
    try:
        session = BrowserSession.get()
        page = session.page

        if selector:
            locator = _resolve_locator(page, selector)
            locator.wait_for(state="visible", timeout=timeout)
            return f"元素已出现: {selector}"
        elif url:
            page.wait_for_url(url, timeout=timeout)
            return f"URL 已变为: {page.url}"
        else:
            # 无参数：等待网络空闲
            page.wait_for_load_state("networkidle", timeout=timeout)
            return f"页面已加载完成: {page.url}"
    except Exception as e:
        return f"等待超时: {e}"
