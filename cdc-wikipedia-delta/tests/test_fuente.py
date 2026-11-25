"""La fuente: análisis del flujo SSE y traducción de eventos, sin red."""

from __future__ import annotations

import json

from cdc.fuente import eventos_sse, interpretar

BASE = {"meta": {"domain": "es.wikipedia.org"}, "wiki": "eswiki", "title": "Quito", "namespace": 0,
        "timestamp": 1795623596, "bot": False, "user": "alguien", "comment": "texto libre"}


def test_sse_une_lineas_y_conserva_el_id():
    flujo = [b": comentario", b"event: message", b'id: [{"offset":1}]', b'data: {"a":', b"data: 1}", b"",
             b"data: {\"b\": 2}", b""]
    assert list(eventos_sse(flujo)) == [('[{"offset":1}]', {"a": 1}), ("", {"b": 2})]


def test_edicion():
    op = interpretar({**BASE, "type": "edit", "minor": True, "length": {"old": 10, "new": 25},
                      "revision": {"old": 1, "new": 2}})
    assert (op["accion"], op["delta"], op["revision"], op["nueva"], op["menor"]) == ("editar", 15, 2, False, True)


def test_pagina_nueva_sin_longitud_anterior():
    op = interpretar({**BASE, "type": "new", "length": {"old": None, "new": 40}, "revision": {"new": 9}})
    assert op["nueva"] is True and op["delta"] == 40


def test_borrado_y_renombre():
    assert interpretar({**BASE, "type": "log", "log_type": "delete", "log_action": "delete"})["accion"] == "borrar"
    op = interpretar({**BASE, "type": "log", "log_type": "move", "log_params": {"target": "Quito (ciudad)"}})
    assert (op["accion"], op["destino"]) == ("renombrar", "Quito (ciudad)")


def test_se_ignora_lo_que_no_cambia_una_pagina():
    canario = {**BASE, "type": "edit", "meta": {"domain": "canary"}}
    casos = [canario, {**BASE, "type": "categorize"}, {**BASE, "type": "log", "log_type": "patrol"},
             {**BASE, "type": "log", "log_type": "move", "log_params": []},
             {**BASE, "type": "log", "log_type": "delete", "log_action": "revision"}, {**BASE, "title": ""}]
    assert [interpretar(c) for c in casos] == [None] * len(casos)


def test_no_se_guardan_datos_de_personas():
    op = interpretar({**BASE, "type": "edit", "length": {"new": 1}, "revision": {"new": 1}})
    texto = json.dumps(op, default=str)
    assert "alguien" not in texto and "texto libre" not in texto
