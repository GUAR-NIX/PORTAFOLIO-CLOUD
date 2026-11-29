import pytest

from lab_lakehouse.generar import generar

SF = 0.01


@pytest.fixture(scope="session")
def datos(tmp_path_factory):
    carpeta = tmp_path_factory.mktemp("datos")
    generar(SF, carpeta)
    return carpeta
