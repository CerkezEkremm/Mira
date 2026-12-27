from dataclasses import dataclass


@dataclass
class Reply:
    intent: str
    spoken: str = ""
    ok: bool = True
    follow_up: bool = False     # cevaptan sonra uyandırma beklemeden dinlemeye devam (sohbet)
    withdraw: bool = False      # tepsiye çekil
    agent: bool | None = None   # True: ajan moduna gir, False: çık, None: değişiklik yok
    quit: bool = False
    detail: str = ""
    ms_route: float = 0.0
    ms_action: float = 0.0
