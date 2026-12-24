"""WOURI — Accès paresseux à la météo dans la cascade de chat (issue #538).

`ChatService.process` chargeait la météo pour 100 % des requêtes, avant le
dispatch vers le handler de langue — donc avant de savoir si la réponse en
ferait le moindre usage. Or quatre entrées de corpus sur 197 exposent la météo,
et les chemins déterministes (date, culture par zone, escalade) n'en lisent
rien. Le cache de 15 min de `weather.get_weather` absorbe l'essentiel, mais le
premier appel de chaque fenêtre coûte jusqu'à 5 s sur le chemin critique.

Ce module remplace la **valeur** par un **accès** : la cascade transporte de
quoi obtenir la météo, et l'appel réseau n'a lieu qu'au premier point qui la
lit vraiment.

Deux garanties, parce que la réponse servie ne doit pas changer :

  - `lazy_weather` **mémorise** : deux lectures d'une même requête voient la
    même donnée, chargée une seule fois — exactement ce que produisait l'appel
    unique en amont ;
  - `resolve_weather` accepte aussi bien un accès paresseux qu'un `dict` ou
    `None` déjà résolus, ce qui laisse intacts les appelants (et les tests) qui
    passent la météo en direct.

Note pour #521 (historisation des observations, constat C-03) : si une
observation doit être persistée à chaque requête, elle ne doit PAS redevenir un
appel bloquant sur le chemin de réponse — c'est précisément ce que cette issue
retire.
"""
from __future__ import annotations

from typing import Awaitable, Callable, Optional, Union

#: Météo déjà résolue (`dict` ou `None`), ou accès paresseux qui la fournira.
WeatherAccess = Callable[[], Awaitable[Optional[dict]]]
WeatherSource = Union[dict, None, WeatherAccess]


def lazy_weather(city: str) -> WeatherAccess:
    """Accès à la météo de `city`, chargée au premier besoin et une seule fois.

    L'absence de donnée (ville inconnue, API en erreur → `None`) est mémorisée
    comme le reste : un `None` ne doit pas provoquer un nouvel appel à chaque
    lecture.
    """
    charge: list[Optional[dict]] = []  # liste vide = pas encore chargée

    async def _acces() -> Optional[dict]:
        if not charge:
            # Import local : `app.services.weather` tire httpx et la config ;
            # il ne doit pas être chargé par le seul import de ce module.
            from app.services.weather import get_weather

            charge.append(await get_weather(city))
        return charge[0]

    return _acces


async def resolve_weather(source: WeatherSource) -> Optional[dict]:
    """Météo effective d'une source : l'accès est appelé, le reste rendu tel quel."""
    if callable(source):
        return await source()
    return source
