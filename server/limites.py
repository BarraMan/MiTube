"""Límites en memoria: peticiones por IP y espera progresiva ante contraseñas fallidas.
Todas las estructuras tienen tope de claves y caducidad para no crecer sin control."""
import threading
import time
from collections import OrderedDict, deque

MAX_CLAVES = 10_000


class LimitePeticiones:
    """Ventana deslizante por clave (IP + ruta)."""

    def __init__(self) -> None:
        self._cubetas: OrderedDict[str, tuple[deque, int]] = OrderedDict()
        self._limpieza = 0.0
        self._lock = threading.Lock()

    def excede(self, clave: str, limite: int, ventana: int) -> bool:
        ahora = time.monotonic()
        with self._lock:
            if ahora - self._limpieza > 60:
                self._limpieza = ahora
                for k in [k for k, (dq, v) in self._cubetas.items() if not dq or dq[-1] < ahora - v]:
                    del self._cubetas[k]
            dq, _ = self._cubetas.setdefault(clave, (deque(), ventana))
            self._cubetas.move_to_end(clave)
            while len(self._cubetas) > MAX_CLAVES:
                self._cubetas.popitem(last=False)
            while dq and dq[0] < ahora - ventana:
                dq.popleft()
            if len(dq) >= limite:
                return True
            dq.append(ahora)
            return False


class FrenoAcceso:
    """Frena la adivinación de contraseñas sin que un tercero pueda bloquear la cuenta.

    - Por cuenta + IP: tras 5 fallos hay que esperar 1 min, y el doble con cada
      fallo adicional hasta 15 min. Solo afecta a la IP que falla.
    - Por cuenta: muchos fallos desde IP distintas activan un tope global que no
      se aplica a las IP donde la cuenta ya tiene una sesión abierta."""

    FALLOS_LIBRES = 5
    ESPERA_BASE = 60
    ESPERA_MAX = 15 * 60
    OLVIDO = 60 * 60
    FALLOS_CUENTA = 40
    VENTANA_CUENTA = 15 * 60

    def __init__(self) -> None:
        self._pares: OrderedDict[tuple[str, str], tuple[int, float, float]] = OrderedDict()
        self._cuentas: OrderedDict[str, deque] = OrderedDict()
        self._lock = threading.Lock()

    def espera(self, cuenta: str, ip: str) -> int:
        """Segundos que faltan para que esta IP pueda volver a intentar con la cuenta."""
        with self._lock:
            _, libre, _ = self._pares.get((cuenta, ip), (0, 0.0, 0.0))
        return max(0, int(libre - time.monotonic() + 0.999))

    def cuenta_saturada(self, cuenta: str) -> bool:
        with self._lock:
            dq = self._cuentas.get(cuenta)
            return (dq is not None and len(dq) >= self.FALLOS_CUENTA
                    and dq[0] > time.monotonic() - self.VENTANA_CUENTA)

    def fallo(self, cuenta: str, ip: str) -> None:
        ahora = time.monotonic()
        with self._lock:
            n, _, ultimo = self._pares.pop((cuenta, ip), (0, 0.0, 0.0))
            n = n + 1 if ahora - ultimo < self.OLVIDO else 1
            espera = 0
            if n >= self.FALLOS_LIBRES:
                espera = min(self.ESPERA_MAX, self.ESPERA_BASE * 2 ** min(n - self.FALLOS_LIBRES, 10))
            self._pares[(cuenta, ip)] = (n, ahora + espera, ahora)
            dq = self._cuentas.pop(cuenta, None) or deque(maxlen=self.FALLOS_CUENTA)
            dq.append(ahora)
            self._cuentas[cuenta] = dq
            for d in (self._pares, self._cuentas):
                while len(d) > MAX_CLAVES:
                    d.popitem(last=False)

    def exito(self, cuenta: str, ip: str) -> None:
        with self._lock:
            self._pares.pop((cuenta, ip), None)
