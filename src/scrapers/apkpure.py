import html
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from src.core.network import NetworkError
from src.scrapers.base import AppMetadata, BaseScraper, DownloadResult, ScraperError

# Direct download links on APKPure download pages, e.g.
# https://d.apkpure.com/b/XAPK/fr.leboncoin?versionCode=100125000&nc=arm64-v8a&sv=32
_DL_LINK = re.compile(r"https://d\.apkpure\.com/b/(XAPK|APK)/([\w.]+)\?[^\"'<>\s]*")


class APKPureError(ScraperError):
    pass

def _pkg_from_url(url: str) -> str:
    # https://apkpure.com/<slug>/<package>
    parts = [p for p in urlparse(url).path.split("/") if p]
    if len(parts) < 2 or not re.fullmatch(r"[\w]+(\.[\w]+)+", parts[1]):
        raise APKPureError(f"Invalid APKPure URL: {url}")
    return parts[1]

def _arch_score(link: str, arch: str) -> int:
    abis = {a for v in parse_qs(urlparse(link).query).get("nc", []) for a in v.split(",") if a}
    if not abis:
        return 2
    if arch in ("all", "both"):
        return 2 if {"arm64-v8a", "armeabi-v7a"} <= abis else 1
    return 2 if arch in abis else -1

class APKPureScraper(BaseScraper):
    def fetch_metadata(self, url: str) -> AppMetadata:
        pkg_name = _pkg_from_url(url)
        versions: list[str] = []
        try:
            page = self.net.get(f"{url}/versions")
            pattern = re.compile(rf"{re.escape(urlparse(url).path)}/download/([\w.\-]+)")
            versions = list(dict.fromkeys(pattern.findall(page)))
        except NetworkError:
            pass
        return AppMetadata(pkg_name=pkg_name, versions=versions)

    def download(self, url: str, version: str, dest: Path, arch: str, dpi: str, version_code: str | None = None) -> DownloadResult:
        pkg_name = _pkg_from_url(url)
        version_f = version.replace(" ", "").lstrip("v")
        links: list[tuple[str, str]] = []
        try:
            page = html.unescape(self.net.get(f"{url}/download/{version_f}"))
            links = [(m.group(1), m.group(0)) for m in _DL_LINK.finditer(page) if m.group(2) == pkg_name]
        except NetworkError as exc:
            if not version_code:
                raise APKPureError(f"Download page not reachable: {exc}") from exc

        if version_code:
            links = [link for link in links if f"versionCode={version_code}" in link[1]] or [("XAPK", f"https://d.apkpure.com/b/XAPK/{pkg_name}?versionCode={version_code}")]
        if not links:
            raise APKPureError("Version not found")

        candidates = sorted(dict.fromkeys(links), key=lambda lk: _arch_score(lk[1], arch), reverse=True)
        kind, link = candidates[0]
        if _arch_score(link, arch) < 0:
            raise APKPureError(f"No matching variant found for arch '{arch}'")

        is_bundle = kind == "XAPK"
        out_path = dest.with_suffix(".apkm") if is_bundle else dest
        self.net.download(link, out_path)
        return DownloadResult(path=out_path, is_bundle=is_bundle)
