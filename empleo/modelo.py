"""Formato común de una oferta, sea cual sea la fuente de la que venga."""

from dataclasses import dataclass, field


@dataclass
class Oferta:
    fuente: str  # conector que la encontró: "google_empleos", "infojobs"...
    id_externo: str  # identificador estable dentro de esa fuente
    url: str  # enlace para abrir la oferta
    titulo: str
    empresa: str = ""
    ubicacion: str = ""
    modalidad: str = ""  # "Remoto", "Presencial"... si la fuente lo indica
    salario: str = ""
    fecha_publicacion: str = ""  # fecha ISO aproximada (Google da «hace 3 días»)
    descripcion: str = ""
    portal: str = ""  # portal donde está publicada (LinkedIn, InfoJobs...)
    enlaces_alternativos: list[str] = field(default_factory=list)
    dias_publicada: int | None = None  # antigüedad al encontrarla; None si no se sabe


@dataclass
class Perfil:
    nombre: str
    palabras_clave: list[str]
    ubicacion: str = ""  # se añade a cada búsqueda ("Valencia", "remoto")
    excluir: list[str] = field(default_factory=list)  # en título, empresa o ubicación
    # Filtros que se aplican a lo que devuelve la fuente:
    ubicaciones_permitidas: list[str] = field(default_factory=list)  # vacía = cualquiera
    solo_remoto: bool = False
    descartar_si_descripcion_contiene: list[str] = field(default_factory=list)
    titulo_debe_contener: list[str] = field(default_factory=list)  # vacía = sin requisito
    ubicaciones_excluidas: list[str] = field(default_factory=list)
    antiguedad_max_dias: int | None = None  # descarta ofertas más antiguas; None = sin límite
    ubicacion_google: str = ""  # parámetro «location» de SerpApi: desde dónde se busca
