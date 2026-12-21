"""Which kind of application form a link leads to, from `skill/standards/form-types.yaml`: the
platform database (how each platform's form is reached, what stands before it, which field
types it uses). The field types themselves are in `field-types.yaml`."""

import functools
import re
from urllib.parse import parse_qs, urlsplit, urlunsplit

import yaml

from .market import skill_root


@functools.cache
def catalogue():
    return yaml.safe_load((skill_root() / "standards/form-types.yaml").read_text("utf-8"))["types"]


def of(url):
    """The form type of an application link; 'generic' for an employer's own form."""
    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower()
    types = catalogue()
    for item in types:
        if any(host == end or host.endswith("." + end) for end in item["hosts"]):
            return item
    if parse_qs(parts.query).get("gh_jid"):
        return types[0]  # a Greenhouse form embedded in a careers page
    return types[-1]


def starts(url):
    """The buttons that open a form on this platform, then those any employer's page may use."""
    found = of(url)
    generic = next(item for item in catalogue() if item["id"] == "generic")
    return list(dict.fromkeys([*(found.get("start") or []), *(generic.get("start") or [])]))


def starts_by_site():
    """[{hosts, start}] for every platform with hosts of its own: the page the posting leads to
    may be another platform's, whose buttons are not the posting's."""
    return [{"hosts": item["hosts"], "start": item.get("start") or []}
            for item in catalogue() if item.get("hosts") and item.get("start")]


def form_page(url, platform=None):
    """The form's own page for a job page, where the platform database knows the rule; else
    None. `platform` names it when the host does not (an employer's own domain)."""
    parts = urlsplit(url or "")
    item = next((t for t in catalogue() if t["id"] == platform), None) if platform else of(url)
    rule = (item or {}).get("form_path")
    if parts.scheme != "https" or not rule or (not platform and item["id"] == "generic"):
        return None
    path, count = re.subn(rule[0], rule[1], parts.path)
    if not count or path == parts.path:
        return None
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, ""))
