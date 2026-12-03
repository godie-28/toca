# Toca: guía rápida

## 1. Abrirla

1. Guarda el archivo **Toca.exe** donde no lo vayas a borrar, por ejemplo en el Escritorio o en Documentos.
2. Haz doble clic.
   - Si aparece **«Windows protegió su PC»**, pulsa **Más información** y luego **Ejecutar de todas formas**.
     Sale porque el archivo no está firmado por una empresa; solo pasa la primera vez.
   - La primera vez tarda unos segundos en abrir.
3. Se abre en **Hoy toca**.

Cerrar la ventana no apaga la app: sigue junto al reloj de Windows, en los iconos ocultos (^). Haz clic en su
icono para volver a abrirla. Para apagarla del todo: clic derecho en el icono → **Salir**.
Para que se abra al entrar en tu cuenta de Windows, haz clic derecho en ese icono y marca **Iniciar con Windows**.
En **Configuración → Aplicaciones → Inicio**, comprueba que **Toca (familia)** esté activada.
Si mueves o renombras el ejecutable, ábrelo desde su ubicación definitiva y vuelve a marcar **Iniciar con Windows**.

### En el Mac

En la publicación de Toca, elige **arm64** si «Acerca de este Mac» indica un chip de Apple (M1, M2 o posterior), o **x86_64** si indica Intel. Abre el ZIP, mueve **Toca.app** a **Aplicaciones** y ábrela desde allí.

En macOS 13 o posterior, acepta **Abrir Toca al iniciar sesión** la primera vez. Si macOS solicita autorización, activa Toca en **Ajustes del Sistema → General → Ítems de inicio**. Puedes revisar la elección desde **Ayuda → Abrir al iniciar sesión…**. Si tu versión de macOS requiere añadirla a mano, selecciona Toca en la lista de apps que se abren al iniciar sesión. Para comprobarlo, cierra sesión y vuelve a entrar en la misma cuenta.

## 2. Lo básico

**Hoy toca** es la pantalla principal.

Para ver Toca en una ventana angosta, pulsa **Versión reducida** en la esquina superior derecha.
Usa **Proyectos / Tareas** para alternar lo que ves. Pulsa el botón de las dos flechas para volver a la ventana grande.

- Escribe abajo lo que vas a hacer y pulsa **Intro**. Se pone en «Ahora».
- Cuando termines, pulsa **Completar**.
- Si haces dos cosas a la vez, en la lista pulsa **A la vez** sobre la segunda.
- Para **cambiar una tarea** (el texto, su proyecto o la hora), pulsa su nombre o el lápiz **✎**. Si pulsas
  «Tarea suelta» (o el nombre del proyecto debajo), se abre directamente para elegir proyecto.
- Si le pones hora, su icono sale en el reloj a esa hora.
- **+ Subtareas** divide una tarea en pasos pequeños.
- Para cambiar el orden de la lista, arrastra las tarjetas.

**Mis proyectos** sirve para algo más grande (una mudanza, un curso, un viaje).
1. Escribe el nombre en **Nuevo proyecto** y pulsa **Crear**.
2. Escribe sus tareas en **Nueva tarea…**, una detrás de otra, pulsando Intro.
3. Si quieres, divide el proyecto en partes con **+ Nueva parte**. Es opcional.
4. Cada día, abre una tarea y pulsa **Hacer hoy**. También puedes pulsar **Hoy →** en «Pendientes», dentro de Hoy toca.

Para cambiar el nombre, abre el proyecto y pulsa **Editar proyecto → Cambiar nombre**. Si lo creaste como proyecto y pertenece a otro, elige **Convertir en tarea madre**, selecciona el proyecto de destino y pulsa **Convertir**. Sus tareas, fechas e historial lo acompañan. En el mismo panel puedes eliminar el proyecto.

Para independizar una tarea madre, selecciónala en el árbol y pulsa **Convertir en proyecto**. Aparecerá en **Mis proyectos** con sus tareas, fechas e historial.

**Rutinas** (las tarjetas pequeñas de «Pendientes»): pulsa una para pasarla a Hoy toca, o el ✓ si ya la hiciste.
- **✎ Editar** abre «Mis rutinas»: arriba las tuyas (toca el nombre para cambiarlo, el icono para cambiarlo,
  **+ Hora** para ponerle hora, **Quitar** para sacarla de tu día); abajo, las de la lista para añadir con un toque, y
  al final **Crear una rutina**.
- Si una rutina tiene hora, su icono sale en el reloj a esa hora. «Comer» ya viene de 12:00 a 14:00.
- Las que terminan en «…» («Cita con…», «Llamar a…») abren un campo con la frase ya empezada: termínala (o cámbiala
  entera) y, si quieres, pon a qué hora. Luego, editando la tarea, puedes añadir la hora de fin.

**Emblema de un proyecto**: ábrelo en Mis proyectos → **Elegir emblema** → busca un icono (casa, viaje, perro…).

**Claro u oscuro**: usa el botón de arriba a la izquierda.

Toca comprueba al abrir y cada seis horas si hay una versión nueva para tu equipo. Solo entonces aparece **Actualizar a …**. En Windows, Toca descarga el ejecutable y se vuelve a abrir. En Mac, **Descargar para Mac** abre el ZIP para tu procesador. Cierra Toca, reemplaza Toca.app en Aplicaciones y ábrela de nuevo. Tus tareas se conservan.

Si tienes la versión 1.1.2 para Mac, usa **Ayuda → Descargar actualizaciones…** para instalar esta primera actualización.

Atajos de teclado: **H** abre Hoy toca, **M** abre Mis proyectos y **Ctrl + Intro** completa la tarea de «Ahora».

## 3. Tus datos

- Se guardan solo en tu ordenador, en `%LOCALAPPDATA%\Toca` en Windows y en `~/Library/Application Support/Toca` en Mac. No hay cuenta ni nube.
- La app hace copias de seguridad automáticas en esa misma carpeta (`data\backups`).
- Si cambias de ordenador, copia esa carpeta al nuevo antes de abrir la app allí.
- Borrar **Toca.exe** no borra tus datos.
