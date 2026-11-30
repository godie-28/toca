# Revisión de usabilidad · Toca para personas externas (2026-11-30)

Revisé la app como la vería un familiar que la abre por primera vez, sin datos, con las **10 heurísticas de Nielsen**.
Pantallas: Hoy, Mis proyectos (galería, árbol y panel), barra superior y menú del icono junto al reloj.
Lo probé en claro y en oscuro, y también en la ventana más pequeña que permite la app (760 × 560).

Gravedad: **4** impide usarla · **3** grave · **2** molesta · **1** cosmético.

| # | Heurística | Problema encontrado | Grav. | Estado |
|---|---|---|---|---|
| 1 | Visibilidad del estado | «Mis proyectos» vacío mostraba una página en blanco («0 proyectos madre») sin decir qué hacer | 4 | **Corregido**: explicación de 3 pasos y tarjeta «Nuevo proyecto» |
| 1 | Visibilidad del estado | Tras añadir una tarea al proyecto, el cursor salía del campo y había que volver a hacer clic | 2 | **Corregido**: el campo sigue activo para escribir la siguiente |
| 2 | Lenguaje del usuario | Palabras internas: «proyecto madre», «rama», «unidad», «propuesta / comprometida», «Backlog», «institución», «insignia», «alcance», «V2» | 3 | **Corregido**: proyecto · parte · tarea · pendientes; se ocultan «V2» y la institución |
| 2 | Lenguaje del usuario | Aviso «En Hoy · es la misma unidad, no una copia» | 2 | **Corregido**: «Pasada a Hoy» |
| 3 | Control y libertad | No se podía crear, renombrar ni eliminar un proyecto desde la app (solo con un archivo de control) | 4 | **Corregido**: Nuevo proyecto, Cambiar nombre, Eliminar proyecto o parte, Eliminar tarea |
| 3 | Control y libertad | Un proyecto eliminado no se puede recuperar desde la app (queda guardado en el historial) | 2 | Pendiente: hay confirmación previa |
| 4 | Consistencia | Las tareas de un proyecto no aparecían en «Pendientes» de Hoy (solo las de sus partes) | 3 | **Corregido** |
| 5 | Prevención de errores | Nombres vacíos o repetidos; borrados sin confirmar | 3 | **Corregido**: avisa de nombre repetido (máximo 80 letras), confirma antes de eliminar un proyecto y pide pulsar dos veces para eliminar una tarea |
| 6 | Reconocer antes que recordar | El cambio claro/oscuro solo existía haciendo clic en el logo (oculto) | 2 | **Corregido**: botón visible «☾ Oscuro / ☀ Claro» |
| 6 | Reconocer antes que recordar | El círculo vacío con «×» de cada tarjeta parecía un botón de borrar | 2 | **Corregido**: se oculta en la edición para compartir |
| 7 | Flexibilidad | Atajos (H, M, Ctrl+Intro, Alt+↑/↓) y arrastrar: bien para usuarios con experiencia | — | Sin cambios |
| 8 | Diseño minimalista | Pestaña «Trabajo», selector de institución, chip de almacenamiento, botón de widget reducido, vista clásica y modos en el menú del icono: herramientas del autor | 3 | **Corregido**: la edición para compartir solo muestra Hoy y Mis proyectos; menú del icono con Abrir, Iniciar con Windows y Salir |
| 8 | Diseño minimalista | Leyenda de estados (incubación, reserva…) en el árbol | 2 | **Corregido**: oculta; las partes nuevas nacen «en desarrollo» sin preguntar |
| 9 | Recuperarse de errores | Mensajes como «No se pudo: …» con el texto técnico del error | 1 | Parcial: los de nombres ya se explican; los de fallo interno siguen genéricos |
| 10 | Ayuda | Sin ayuda de primer uso | 3 | **Corregido**: textos de primer uso en Hoy y Mis proyectos, y `GUIA_FAMILIA.md` |

## Limitaciones conocidas (para decidir más adelante)

- Solo Windows 10/11. El archivo no lleva firma digital, así que Windows avisa la primera vez.
- Un único archivo tarda unos segundos en abrirse, porque se descomprime en cada arranque.
- En ventanas pequeñas, el panel derecho del árbol tapa parte de él (se puede mover el árbol arrastrando).
- Los datos están solo en ese ordenador: no hay sincronización entre equipos.
- No se ha probado todavía en otro ordenador físico. Sí se ha probado como «ordenador nuevo» simulado, con una
  carpeta de datos vacía.
