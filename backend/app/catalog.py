"""Каталог моделей Higgsfield.

Higgsfield публикует документацию каждой модели в Markdown: страница категории → страница семейства →
страница варианта (workflow) с адресом запроса и полной JSON-схемой параметров. Мы читаем эти страницы
и сохраняем схему в базу, а интерфейс строит по ней форму. Новые модели появляются после кнопки
«Обновить каталог» без доработок кода."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import settings
from .models import CatalogModel, now

log = logging.getLogger(__name__)

CATEGORIES = {"video": "video-generation", "image": "image-generation"}
LINK = re.compile(r"\((https://docs\.higgsfield\.ai/docs/models/[a-z0-9._-]+(?:/[a-z0-9._-]+)?\.md)\)")
ENDPOINT_ID = re.compile(r"\*\*Endpoint ID:\*\*\s*`([^`]+)`")
TITLE = re.compile(r"^#\s+(.+?)\s*$", re.M)
DESCRIPTION = re.compile(r"^>\s+(?!##)(?!\[)(.+?)\s*$", re.M)
SCHEMA_BLOCK = re.compile(r"Complete JSON schema\s*\n((?:>.*\n?)+)", re.M)


@dataclass
class Workflow:
    endpoint_id: str
    family: str
    family_name: str
    title: str
    category: str
    description: str = ""
    input_schema: dict = field(default_factory=dict)
    usage_notes: list[str] = field(default_factory=list)
    docs_url: str = ""


def _section(text: str, heading: str) -> str:
    match = re.search(rf"^##\s+{re.escape(heading)}\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    return match.group(1) if match else ""


def parse_schema(text: str) -> dict:
    block = SCHEMA_BLOCK.search(text)
    if not block:
        return {}
    lines = [re.sub(r"^>\s?", "", line) for line in block.group(1).splitlines()]
    # пропускаем строку ```json theme={...} и берём только тело блока кода
    fence = [i for i, line in enumerate(lines) if line.lstrip().startswith("```")]
    if len(fence) >= 2:
        lines = lines[fence[0] + 1:fence[1]]
    body = "\n".join(lines)
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end < start:
        return {}
    try:
        data = json.loads(body[start:end + 1])
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def parse_workflow(text: str, url: str, family: str, family_name: str, category: str) -> Workflow | None:
    endpoint = ENDPOINT_ID.search(text)
    if not endpoint:
        return None
    title = TITLE.search(text)
    desc = DESCRIPTION.search(text)
    notes = [re.sub(r"\\(.)", r"\1", n.strip()) for n in re.findall(r"^\*\s+(.+)$", _section(text, "Usage notes"), re.M)]
    clean_title = (title.group(1) if title else endpoint.group(1)).removesuffix(" API").strip()
    return Workflow(endpoint_id=endpoint.group(1).strip("/"), family=family, family_name=family_name,
                    title=clean_title, category=category, description=desc.group(1) if desc else "",
                    input_schema=parse_schema(text), usage_notes=notes, docs_url=url.removesuffix(".md"))


def family_links(text: str) -> list[str]:
    return sorted({u for u in LINK.findall(text) if u.count("/models/") == 1 and u.split("/models/")[1].count("/") == 0})


def workflow_links(text: str, family: str) -> list[str]:
    prefix = f"https://docs.higgsfield.ai/docs/models/{family}/"
    return sorted({u for u in LINK.findall(text) if u.startswith(prefix)})


async def _get(client: httpx.AsyncClient, url: str) -> str:
    resp = await client.get(url)
    resp.raise_for_status()
    return resp.text


async def fetch_catalog(concurrency: int = 6) -> list[Workflow]:
    base = settings.higgsfield_docs_url.rstrip("/")
    sem = asyncio.Semaphore(concurrency)
    found: dict[str, Workflow] = {}

    async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers={"User-Agent": "ways-app"}) as client:
        async def one_family(url: str, category: str) -> None:
            family = url.rsplit("/", 1)[1].removesuffix(".md")
            async with sem:
                try:
                    text = await _get(client, url)
                except httpx.HTTPError as exc:
                    log.warning("каталог: %s: %s", url, exc)
                    return
            title = TITLE.search(text)
            family_name = title.group(1).removesuffix(" API").strip() if title else family
            for wf_url in workflow_links(text, family):
                async with sem:
                    try:
                        wf_text = await _get(client, wf_url)
                    except httpx.HTTPError as exc:
                        log.warning("каталог: %s: %s", wf_url, exc)
                        continue
                wf = parse_workflow(wf_text, wf_url, family, family_name, category)
                if wf:
                    found[wf.endpoint_id] = wf

        jobs = []
        for category, page in CATEGORIES.items():
            text = await _get(client, f"{base}/models/{page}.md")
            jobs += [one_family(u, category) for u in family_links(text)]
        await asyncio.gather(*jobs)
    return sorted(found.values(), key=lambda w: (w.category, w.family, w.title))


async def save(session: AsyncSession, workflows: list[Workflow]) -> dict:
    existing = {m.endpoint_id: m for m in (await session.scalars(select(CatalogModel))).all()}
    added = updated = 0
    for wf in workflows:
        row = existing.get(wf.endpoint_id)
        if row is None:
            session.add(CatalogModel(endpoint_id=wf.endpoint_id, family=wf.family, family_name=wf.family_name,
                                     title=wf.title, category=wf.category, description=wf.description,
                                     input_schema=wf.input_schema, usage_notes=wf.usage_notes, docs_url=wf.docs_url))
            added += 1
        else:
            # цены и «включено» задаёт владелец — их не трогаем
            row.family, row.family_name, row.title, row.category = wf.family, wf.family_name, wf.title, wf.category
            row.description, row.input_schema, row.usage_notes, row.docs_url = (
                wf.description, wf.input_schema, wf.usage_notes, wf.docs_url)
            row.updated_at = now()
            updated += 1
    await session.commit()
    return {"added": added, "updated": updated, "total": len(workflows)}


async def sync(session: AsyncSession) -> dict:
    return await save(session, await fetch_catalog())
