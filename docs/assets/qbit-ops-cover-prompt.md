# Обложка Qbit-Ops

[Текущая обложка для README](qbit-ops-cover-v4.png) сочетает растровый фон и векторный куб. Ориентиром по композиции и фактуре послужила [обложка Park](https://github.com/radik-dav/park/blob/main/docs/assets/park-cover.png).

## Версия 4. Перспектива сцены

В [исходнике SVG](qbit-ops-cover-v4.svg) пропорции верхней грани подобраны по малому голубому кубу на обложке. Высота этой грани в проекции составляет 128 px при ширине 492 px, то есть около 26%. Боковые грани зеркальны относительно оси x = 1120. Переднее ребро имеет высоту 324 px, дальнее — около 305 px. Тонкое основание повторяет наклон нижних рёбер.

Для экспорта положите [фон](qbit-ops-cover-background.png) рядом с SVG и выполните из корня проекта

```sh
rsvg-convert docs/assets/qbit-ops-cover-v4.svg -o docs/assets/qbit-ops-cover-v4.png
```

## Версия 3. Изометрическая проекция

В [исходнике SVG](qbit-ops-cover-v3.svg) три видимые грани получены поворотом одного ромба на 0°, 120° и 240° относительно точки (1120, 462). Проекция каждого из 12 рёбер имеет длину 284 px. Для наклонных рёбер смещения равны 142√3 px по горизонтали и 142 px по вертикали. Задние рёбра показаны слабым пунктиром. Изометрия сохраняет равный масштаб по трём осям без перспективного сокращения дальних рёбер.

Файл [фона](qbit-ops-cover-background.png) должен находиться рядом с SVG. Для экспорта PNG из корня проекта выполните команду

```sh
rsvg-convert docs/assets/qbit-ops-cover-v3.svg -o docs/assets/qbit-ops-cover-v3.png
```

Фон подготовлен встроенным генератором изображений OpenAI из второй версии по следующему промпту.

Create a clean background plate for later vector typesetting, editing the supplied wide 2:1 GitHub banner. Remove the entire purple transparent cubic box around the neural network, ALL its wireframe edges and ALL its dotted surfaces and the glowing square base plate beneath it. Keep the actual floating neural network inside it, its cyan and violet neurons and their beautiful thin connections exactly where they are. The neural network is suspended in dark empty space with no container or supporting object of any kind. Continue the midnight blue server room and blue grid floor naturally into the erased areas, keeping a soft purple ambient reflection on the floor only. Keep the incoming glowing cyan lines to the left touching the cyan neural nodes. Keep the amber chart callout ending in a small gold dot in the same position. Preserve everything else including exact title "Qbit-Ops", subtitle "AI-NATIVE MLOPS PLATFORM", server racks, small pipeline nodes, graph, diagram, dimensions, and framing. No cube around the neural net. No vertical lines through the neural net. No platform below it. No new elements, text, or borders.

## Правка геометрии куба от 13 декабря 2026 года

[Вторая версия](qbit-ops-cover-v2.png) сохранена для сравнения. Встроенный генератор изображений OpenAI получил [исходную обложку](qbit-ops-cover.png) и следующий промпт.

Precise localized retouch of the supplied 2:1 GitHub banner. Fix ONLY the geometry of the large transparent purple cube enclosing the neural network at center-right. The top front corner is visibly shifted left and the top face is skewed. Reconstruct the bright violet wireframe with ruler-straight edges as a PERFECTLY BILATERALLY SYMMETRIC, orthographically projected cube seen exactly corner-on, 45 degrees yaw. Both visible side faces MUST have IDENTICAL projected widths. The roof must be a perfect diamond rhombus symmetrical about a central vertical axis. The topmost back corner, the nearest top corner, and the bottom front corner MUST all be vertically aligned at the exact same X, on the midline between left and right side edges. Show a continuous straight fine luminous violet front vertical edge down the exact center of this cube, visible in front of the neural net. Left and right outer corners at precisely equal heights. For the supplied 1774x887 reference use these target coordinates: top diamond back (1115,211), left (875,277), front (1115,343), right (1355,277). Bottom diamond identical translated down by 340 pixels. Match the base plinth to this exact alignment. Maintain the translucent purple dots and glow and the bright network neurons centered inside. Do not introduce any annotations or numbers. Preserve all remaining pixels as faithfully as possible including the white title "Qbit-Ops", subtitle "AI-NATIVE MLOPS PLATFORM", original lettering, colors, server racks, cyan pipeline, graph, scale and full canvas framing. No cropping or other design changes.

## Исходный промпт

Create a finished premium GitHub README cover, ultra-wide 2:1 landscape banner (ideally 2048 × 1024). An original cinematic technical visualization for an AI-assisted MLOps platform. A near-black midnight indigo environment seen in three-quarter isometric perspective, entirely built from thousands of exquisitely sharp luminous point-cloud dots and fine wireframe edges. A glowing machine-learning pipeline travels from the lower left into the right: a small cylindrical stack of cyan training data, splitting into several smaller geometric compute nodes on separate branches of finely traced luminous fiber-optic paths which converge into one spectacular large transparent violet volumetric cube on the center-right. Suspended inside that cube is a fully dimensional trained neural network, clear parallel layers of luminous interconnected cyan and lilac neuron points, delicate connecting strands, bright white core. In the far background shadowy rows of GPU server racks indicated by receding sparse point clouds, a dark gridded floor, tiny amber signals. Behind and to the right of the hero cube one elevated elegant tilted transparent glass panel with a fine amber illuminated rim connected by a fine amber callout line to the cube, showing an unmistakable graph of two descending training loss curves in cyan and amber on a subtle grid without any text or numbers. Emphasize visual hierarchy, engineered precision, substantial dimensionality, negative space and beautiful restrained glow. Electric cyan, deep blue and ultraviolet are dominant, amber only as a small complementary accent. No city, no cars, no people, no robots or brains.
Upper left is clean near-black negative space reserved for TWO lines of perfectly typeset typography. Align flush left with generous padding (4% width, 6% height). The first line reads exactly "Qbit-Ops" (capital Q lowercase bit hyphen capital O lowercase ps), very large bold pure white modern geometric sans serif, very crisp, about 38% of canvas width. The line immediately beneath reads exactly "AI-NATIVE MLOPS PLATFORM" in smaller bold uppercase white sans serif, about the same width. Clear separation and no overlap with the illustration. These two lines are the ONLY text anywhere. No badges, watermarks, extra labels or icons. The image must read clearly when scaled down to GitHub README width. Full bleed, no outer border.
