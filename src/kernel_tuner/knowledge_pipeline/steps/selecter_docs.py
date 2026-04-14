import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _normalize_key(key: str) -> str:
    return re.sub(r"[^a-z0-9_.-]+", "", (key or "").strip().lower())


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def _split_rst_sections(text: str) -> List[Tuple[str, str]]:
    lines = text.splitlines()
    sections: List[Tuple[str, str]] = []

    title = None
    start = 0
    i = 0
    while i < len(lines) - 1:
        cur = lines[i].rstrip()
        nxt = lines[i + 1].rstrip()
        if cur and nxt and len(nxt) >= max(3, len(cur)) and len(set(nxt)) == 1 and nxt[0] in "=-~^\"`'":
            if title is not None:
                body = "\n".join(lines[start:i]).strip()
                sections.append((title, body))
            title = cur.strip()
            start = i + 2
            i += 2
            continue
        i += 1

    if title is not None:
        body = "\n".join(lines[start:]).strip()
        sections.append((title, body))
    return sections


def _first_paragraph(text: str, max_chars: int) -> str:
    if not text:
        return ""
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    if not paragraphs:
        return ""
    p = re.sub(r"\s+", " ", paragraphs[0]).strip()
    return p[:max_chars]


class SysctlDocIndex:
    def __init__(self, docs_root: Path, max_excerpt_chars: int = 420):
        self.docs_root = docs_root
        self.max_excerpt_chars = max_excerpt_chars
        self.by_full_key: Dict[str, Dict[str, str]] = {}
        self.by_basename: Dict[str, Dict[str, str]] = {}

    def build(self) -> None:
        if not self.docs_root.exists():
            return

        rst_files = sorted(self.docs_root.glob("*.rst"))
        for rst in rst_files:
            group = rst.stem.lower()
            if group == "index":
                continue

            text = _read_text(rst)
            sections = _split_rst_sections(text)

            net_subdir: Optional[str] = None
            for title, body in sections:
                title_norm = _normalize_key(title)
                if not title_norm:
                    continue

                if group == "net":
                    m = re.search(r"/proc/sys/net/([a-z0-9_]+)", title.lower())
                    if m:
                        net_subdir = m.group(1)

                if not re.fullmatch(r"[a-z0-9_.-]{2,80}", title_norm):
                    continue

                doc_excerpt = _first_paragraph(body, self.max_excerpt_chars)
                if not doc_excerpt:
                    continue

                if group == "net" and net_subdir:
                    full_key = f"net.{net_subdir}.{title_norm}"
                elif group == "net":
                    full_key = f"net.{title_norm}"
                else:
                    full_key = f"{group}.{title_norm}"

                source = f"{rst.name}#{title_norm}"
                payload = {"description": doc_excerpt, "source": source}
                self.by_full_key[_normalize_key(full_key)] = payload
                self.by_basename[_normalize_key(title_norm)] = payload

    def lookup(self, param_name: str) -> Optional[Dict[str, str]]:
        key = _normalize_key(param_name)
        if not key:
            return None
        hit = self.by_full_key.get(key)
        if hit:
            return hit

        base = key.split(".")[-1]
        return self.by_basename.get(base)


def inject_sysctl_doc_descriptions(
    items: List[Dict[str, Any]],
    docs_root: Optional[str] = None,
    max_excerpt_chars: int = 420,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    if not items:
        return items, {"enabled": False, "reason": "empty_input"}

    if docs_root:
        root = Path(docs_root)
    else:
        root = (
            Path(__file__).resolve().parents[4]
            / "data"
            / "knowledge_base"
            / "reference_docs"
            / "linux"
            / "Documentation"
            / "admin-guide"
            / "sysctl"
        )

    index = SysctlDocIndex(root, max_excerpt_chars=max_excerpt_chars)
    index.build()

    if not index.by_full_key and not index.by_basename:
        return items, {
            "enabled": False,
            "reason": "doc_index_empty",
            "doc_root": str(root),
        }

    matched = 0
    appended = 0
    injected_only = 0

    out: List[Dict[str, Any]] = []
    for item in items:
        new_item = dict(item)
        name = str(new_item.get("name") or "")
        doc = index.lookup(name)
        if not doc:
            out.append(new_item)
            continue

        matched += 1
        doc_desc = doc.get("description", "")
        doc_source = doc.get("source", "")

        if doc_desc:
            new_item["kernel_doc_description"] = doc_desc
        if doc_source:
            new_item["kernel_doc_source"] = doc_source

        cur_desc = str(new_item.get("description") or "").strip()
        if cur_desc:
            if doc_desc and doc_desc not in cur_desc:
                new_item["description"] = f"{cur_desc}\n[KernelDoc] {doc_desc}"
                appended += 1
        else:
            if doc_desc:
                new_item["description"] = doc_desc
                injected_only += 1

        out.append(new_item)

    stats = {
        "enabled": True,
        "doc_root": str(root),
        "indexed_full_keys": len(index.by_full_key),
        "indexed_basenames": len(index.by_basename),
        "matched": matched,
        "description_appended": appended,
        "description_injected_only": injected_only,
        "total": len(items),
    }
    return out, stats
