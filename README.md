<p align="center"><img src="v2/hoy/web/toca.svg" width="96" height="96" alt="Icono de Toca: un triángulo naranja sobre fondo verde muy oscuro"></p>

## Toca

**Tu día, una cosa a la vez.**

Toca es una aplicación para Windows que te ayuda a organizar el día y avanzar en tus proyectos personales. Eliges unas pocas cosas para hoy, decides por cuál empezar y las completas de una en una.

En **Hoy toca** tienes la tarea actual, lo que viene después y tus rutinas. Puedes ordenar los pendientes, ponerles hora y dejar para otro día lo que pueda esperar.

En **Mis proyectos** organizas lo que quieres hacer en partes y tareas. Cada vez que completas una, ves cómo avanza el proyecto.

Mientras trabajas, la **vista compacta** mantiene la tarea actual y el reloj en una pequeña ventana, para que puedas seguir con lo tuyo sin perder el hilo.

Toca funciona sin conexión y sin crear una cuenta. Tus tareas, proyectos y rutinas se guardan en tu computador. Con conexión a internet, Toca comprueba si hay una versión nueva y muestra «Actualizar a …» cuando está lista para descargar.

Abres Toca, eliges qué hacer ahora y empiezas.

## Usarla (sin instalar nada)

1. Descarga `Toca.exe` desde la sección **Releases** de este repositorio.
2. Haz doble clic. La primera vez Windows puede mostrar «Windows protegió su PC», porque el archivo no lleva firma
   digital: pulsa **Más información → Ejecutar de todas formas**.
3. La app abre en **Hoy toca**. Crea tu primer proyecto en **Mis proyectos**.

Requisitos: Windows 10 u 11 (usa Microsoft Edge WebView2, que ya viene con Windows).
Instrucciones para la familia, paso a paso: [GUIA_FAMILIA.md](GUIA_FAMILIA.md).

## Construirla desde el código

Necesitas Python 3.12 o más reciente en Windows.

```powershell
py -3 -m venv .venv-desktop
.venv-desktop\Scripts\pip install -r requirements-desktop.txt
.venv-desktop\Scripts\python tools\build_desktop.py --familia
```

El archivo queda en `build\familia\Toca.exe`: un único archivo que se puede compartir.

Para probar la interfaz en el navegador, sin compilar:

```powershell
$env:BARRERAPP_EDICION = "familia"; py -3 -m v2.server --port 8790
```

Pruebas automáticas: `py -3 -m unittest discover -s tests -t .`

## Cómo está hecha

| Carpeta | Qué hay |
|---|---|
| `v2/` | la app actual: servidor local (`server.py`), pantallas Hoy toca y Mis proyectos (`hoy/web`) |
| `pulso/` | el núcleo: proyectos, tareas, copias de seguridad, ventana de escritorio (`desktop/`) |
| `pulso/perfil.py` | qué copia es: la del autor o una edición para compartir (arranca vacía) |
| `tools/` | compilación (`build_desktop.py`) y utilidades |
| `tests/` | pruebas automáticas |

Solo Python estándar en el núcleo. La ventana de escritorio usa pywebview, pystray y Pillow, y se compila con
PyInstaller.

## Publicar una versión nueva

1. Sube el número en `pulso/version.py` (por ejemplo `1.2.0`).
2. Compila con el repositorio de donde se actualizan las copias:
   `.venv-desktop\Scripts\python tools\build_desktop.py --familia --repo USUARIO/REPOSITORIO`
3. En GitHub, crea una **Release** con la etiqueta `v1.2.0` y adjunta `build\familia\Toca.exe`
   (el archivo tiene que llamarse así).

Las copias instaladas lo detectan al abrirse (y cada 6 horas) y muestran «Actualizar a 1.2.0». El repositorio tiene
que ser público para que las copias puedan consultarlo sin contraseña.

## Créditos

Iconos: [Lucide](https://lucide.dev) (licencia ISC, `pulso/web/LICENCIA-iconos-lucide.txt`).

## Privacidad

- Los datos viven solo en el ordenador de cada persona, con copias de seguridad automáticas en su carpeta.
- La app escucha solo en `127.0.0.1` (tu propio equipo). Lo único que sale a internet es la consulta de
  actualizaciones a GitHub (qué versión es la última), sin ningún dato tuyo.
- La edición para compartir no registra actividad del ordenador ni lee conversaciones.
