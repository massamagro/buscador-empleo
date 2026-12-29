class FuenteError(Exception):
    """Error de una fuente, con un mensaje apto para mostrar en la app."""


class FuenteBloqueada(FuenteError):
    """La fuente rechaza la clave o no quedan búsquedas: no sirve de nada seguir."""


class LimiteDiario(FuenteBloqueada):
    """Se ha alcanzado tu `limite_diario`. No es un fallo."""
