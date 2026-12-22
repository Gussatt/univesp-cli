"""Shared pytest fixtures and realistic AVA UNIVESP Moodle HTML/JSON payloads."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from univesp_cli.config import Settings


@pytest.fixture()
def tmp_settings(tmp_path: Path) -> Settings:
    """Isolated Settings pointing all state/cache/config paths into tmp_path."""
    settings = Settings(
        state_dir=tmp_path / "state",
        cache_dir=tmp_path / "cache",
        config_dir=tmp_path / "config",
        timeout_seconds=5.0,
        connect_timeout_seconds=2.0,
        max_retries=2,
        session_ttl_seconds=3600,
        max_download_bytes=1024 * 1024,
        use_cache=True,
    )
    settings.ensure_dirs()
    return settings


SAMPLE_COURSES_JSON: dict[str, Any] = {
    "courses": [
        {
            "id": 20129,
            "fullname": "Disciplina Paulista de Acessibilidade e Inclusão - DPA005 - Turma 001",
            "shortname": "DPA005-2026S2B1-T001",
            "idnumber": "DPA005-2026S2B1-T001",
            "progress": 100,
            "hasprogress": True,
            "hidden": False,
            "isfavourite": False,
            "startdate": 1792378800,
            "enddate": 1797303600,
            "viewurl": "https://ava.univesp.br/course/view.php?id=20129",
        },
        {
            "id": 19105,
            "fullname": "Inteligência Artificial na Prática Acadêmica e Profissional - COM170 - BIA - Turma 005",
            "shortname": "COM170-BIA-DRP14-2026S2-T005",
            "idnumber": "COM170-BIA-DRP14-2026S2-T005",
            "progress": 98,
            "hasprogress": True,
            "hidden": False,
            "isfavourite": True,
            "viewurl": "https://ava.univesp.br/course/view.php?id=19105",
        },
        {
            "id": 19124,
            "fullname": "Matemática Básica - MMB002 - BIA - Turma 001",
            "shortname": "MMB002-BIA-2026S2B2-T001",
            "idnumber": "MMB002-BIA-2026S2B2-T001",
            "progress": 100,
            "hasprogress": True,
            "hidden": False,
            "viewurl": "https://ava.univesp.br/course/view.php?id=19124",
        },
    ]
}

SAMPLE_COURSE_STATE_JSON: str = json.dumps(
    {
        "course": {"id": "20129", "sectionlist": ["103567", "103568", "103571"]},
        "section": [
            {
                "id": "103567",
                "section": 0,
                "number": 0,
                "title": "Geral",
                "cmlist": ["292625"],
                "visible": True,
                "sectionurl": "https://ava.univesp.br/course/section.php?id=103567",
            },
            {
                "id": "103568",
                "section": 1,
                "number": 1,
                "title": "Semanas",
                "cmlist": ["292636", "292653"],
                "visible": True,
                "sectionurl": "https://ava.univesp.br/course/section.php?id=103568",
            },
            {
                "id": "103571",
                "section": 4,
                "number": 4,
                "title": "Certificado",
                "cmlist": ["292655"],
                "visible": True,
                "component": "mod_subsection",
                "itemid": "99",
            },
        ],
        "cm": [
            {
                "id": "292625",
                "name": "Avisos",
                "module": "forum",
                "modname": "Fórum",
                "sectionid": "103567",
                "sectionnumber": 0,
                "visible": True,
                "uservisible": True,
                "url": "https://ava.univesp.br/mod/forum/view.php?id=292625",
            },
            {
                "id": "292636",
                "name": "S7 - Ampliando conhecimento sobre acessibilidade e inclusão",
                "module": "page",
                "modname": "Página",
                "sectionid": "103568",
                "sectionnumber": 1,
                "visible": True,
                "uservisible": True,
                "completionstate": 1,
                "isoverallcomplete": True,
                "url": "https://ava.univesp.br/mod/page/view.php?id=292636",
            },
            {
                "id": "292653",
                "name": "7 - Atividade Avaliativa",
                "module": "quiz",
                "modname": "Questionário",
                "sectionid": "103568",
                "sectionnumber": 1,
                "visible": True,
                "uservisible": True,
                "completionstate": 0,
                "isoverallcomplete": False,
                "url": "https://ava.univesp.br/mod/quiz/view.php?id=292653",
            },
            {
                "id": "292655",
                "name": "Certificado",
                "module": "coursecertificate",
                "modname": "Certificado do curso",
                "sectionid": "103571",
                "sectionnumber": 4,
                "visible": True,
                "uservisible": True,
                "url": "https://ava.univesp.br/mod/coursecertificate/view.php?id=292655",
            },
        ],
    }
)

SAMPLE_GRADES_OVERVIEW_HTML = """
<html><body>
<table id="overview-grade" class="generaltable">
  <thead><tr><th>Nome do curso</th><th>Nota</th></tr></thead>
  <tbody>
    <tr><td><a href="https://ava.univesp.br/grade/report/user/index.php?id=20129">Disciplina Paulista de Acessibilidade e Inclusão - DPA005 - Turma 001</a></td><td>10,00</td></tr>
    <tr><td><a href="https://ava.univesp.br/grade/report/user/index.php?id=18880">Ética, cidadania e Sociedade - SOC100 - BIA - Turma 001</a></td><td>61,20</td></tr>
    <tr><td><a href="https://ava.univesp.br/grade/report/user/index.php?id=19124">Matemática Básica - MMB002 - BIA - Turma 001</a></td><td>-</td></tr>
  </tbody>
</table>
</body></html>
"""

SAMPLE_WEIGHTED_GRADES_HTML = """
<html><body>
<table class="user-grade">
  <thead>
    <tr>
      <th>Item de nota</th>
      <th>Peso calculado</th>
      <th>Nota</th>
      <th>Intervalo</th>
      <th>Porcentagem</th>
      <th>Feedback</th>
      <th>Contribuição para o total do curso</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <th class="column-itemname"><a href="https://ava.univesp.br/mod/quiz/view.php?id=292647">Questionário 1 - Atividade Avaliativa</a></th>
      <td class="column-weight">11,11 %</td>
      <td class="column-grade">10,00 Ações Análise de nota</td>
      <td class="column-range">0–10</td>
      <td class="column-percentage">100,00 %</td>
      <td class="column-feedback"></td>
      <td class="column-contributiontocoursetotal">11,11 %</td>
    </tr>
    <tr class="baggt">
      <th class="column-itemname">Forma de agregação das notas Total do curso</th>
      <td class="column-weight">-</td>
      <td class="column-grade">10,00</td>
      <td class="column-range">0–10</td>
      <td class="column-percentage">100,00 %</td>
      <td class="column-feedback"></td>
      <td class="column-contributiontocoursetotal">-</td>
    </tr>
  </tbody>
</table>
</body></html>
"""

SAMPLE_COMPACT_GRADES_HTML = """
<html><body>
<table class="user-grade">
  <thead><tr><th>Item de nota</th><th>Nota</th><th>Feedback</th></tr></thead>
  <tbody>
    <tr>
      <th class="column-itemname">Questionário S1 - Atividade Avaliativa</th>
      <td class="column-grade">10,00 Ações Análise de nota</td>
      <td class="column-feedback">&nbsp;</td>
    </tr>
    <tr>
      <th class="column-itemname">Nota calculada Média AVA</th>
      <td class="column-grade">10,00</td>
      <td class="column-feedback">&nbsp;</td>
    </tr>
  </tbody>
</table>
</body></html>
"""

SAMPLE_PAGE_HTML = """
<html>
<head><title>DPA005: S7 - Ampliando conhecimento | UNIVESP</title></head>
<body>
<div class="page-header-headings"><h1>S7 - Ampliando conhecimento sobre acessibilidade</h1></div>
<div role="main">
  <div class="ava-scope">
    <a href="https://ava.univesp.br/my/">Painel</a>
    <a href="https://assets.univesp.br/blackboard/plano-de-ensino/disciplinas/DPA001.html">Plano de Ensino</a>
    <section class="video-card">
      <h3>Videoaula 10 - Ampliando conhecimento</h3>
      <iframe src="https://www.youtube.com/embed/Hq4e6t6fhHw"></iframe>
      <a href="https://youtu.be/E54aFmKBKVY">Audiodescrição</a>
      <a href="https://assets.univesp.br/disciplinas/dpa/pdf/s7-videoaula-ampliando-conhecimentos.pdf">Slides de Apoio</a>
      <p>Nesta videoaula mergulhamos no universo da acessibilidade e inclusão no ensino superior.</p>
    </section>
    <section class="readings">
      <a href="https://assets.univesp.br/disciplinas/dpa/pdf/s7-cartilha-de-boas-praticas-para-inclusao-das-pessoas-com.pdf">Texto-base 1: Cartilha de boas práticas</a>
      <a href="https://apps.univesp.br/tabela-periodica-acessivel/">REA: Tabela periódica acessível</a>
    </section>
  </div>
</div>
</body></html>
"""

SAMPLE_FORUM_HTML = """
<html><body>
<table>
  <tr class="discussion pinned" data-region="discussion-list-item" data-discussionid="238961">
    <td><a href="https://ava.univesp.br/mod/forum/discuss.php?d=238961" title="IV Evento de Acessibilidade">IV Evento de Acessibilidade</a></td>
    <td class="author"><div class="author-info"><div>Cristina Bressaglia Lucon</div><div>10 nov. 2026</div></div></td>
    <td class="lastpost"><time>10 nov. 2026, 11:02</time></td>
    <td class="replies">2</td>
  </tr>
</table>
</body></html>
"""

SAMPLE_THREAD_HTML = """
<html><body>
<h3 class="discussionname">IV Evento de Acessibilidade</h3>
<article data-region="post" data-post-id="1179435">
  <header>
    <h3 data-region-content="forum-post-core-subject">IV Evento de Acessibilidade</h3>
    <a href="https://ava.univesp.br/user/view.php?id=99">Cristina Bressaglia Lucon</a>
    <time>terça-feira, 10 nov. 2026, 11:02</time>
  </header>
  <div data-region-content="forum-post-core">
    <div class="post-content-container">
      <p>Participe do IV Evento de Acessibilidade e Inclusão da Univesp.</p>
      <p><a href="https://youtube.com/live/kwnxRAUl9IY?feature=share">Mesa de abertura</a></p>
      <p><a href="https://univesp.br/acessibilidade/">Portal Acessibilidade</a></p>
    </div>
  </div>
</article>
</body></html>
"""

SAMPLE_QUIZ_HTML = """
<html>
<head><title>DPA005: 7 - Atividade Avaliativa | UNIVESP</title></head>
<body>
<div class="page-header-headings"><h1>7 - Atividade Avaliativa</h1></div>
<div role="main">
  <p>Aberto: segunda-feira, 30 nov. 2026, 00:00 Fechado: segunda-feira, 14 dez. 2026, 23:59</p>
  <p>Tentativas permitidas: 2 Método de avaliação: Nota mais alta A sua nota final neste questionário é 10,00/10,00.</p>
  <table>
    <tr><th>Situação</th><td>Finalizada</td></tr>
    <tr><th>Iniciado</th><td>segunda-feira, 07 dez. 2026, 14:37</td></tr>
    <tr><th>Concluído</th><td>segunda-feira, 07 dez. 2026, 14:37</td></tr>
    <tr><th>Duração</th><td>39 segundos</td></tr>
    <tr><th>Nota</th><td>10,00 de um máximo de 10,00 (100%)</td></tr>
  </table>
</div>
</body></html>
"""

SAMPLE_CERT_HTML = """
<html><body>
<div role="main">
  <a href="https://ava.univesp.br/admin/tool/certificate/view.php?code=0000000000XX">Baixar certificado</a>
</div>
</body></html>
"""
