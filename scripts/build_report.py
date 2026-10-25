"""Сборка отчёта ЛР 2 в DOCX из сохранённых результатов экспериментов."""

from __future__ import annotations

import json
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
FIGURES = REPORTS / "figures"

DARK = RGBColor(0x1F, 0x3A, 0x5F)
ACCENT = RGBColor(0x0F, 0x6B, 0x6B)
GREY = RGBColor(0x55, 0x5F, 0x6D)


def _fmt(value: float | int | None, digits: int = 3) -> str:
    if value is None:
        return "—"
    if isinstance(value, int):
        return str(value)
    return f"{value:.{digits}f}"


def _set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def _set_repeat_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    tr_pr.append(tbl_header)


def _add_page_number(paragraph) -> None:
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run("Стр. ")
    run.font.size = Pt(9)
    run.font.name = "Times New Roman"
    run.font.color.rgb = GREY
    run = paragraph.add_run()
    run.font.size = Pt(9)
    run.font.name = "Times New Roman"
    run.font.color.rgb = GREY
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(end)


class Report:
    def __init__(self) -> None:
        self.doc = Document()
        self._setup()
        self._cover()

    def _setup(self) -> None:
        section = self.doc.sections[0]
        section.page_width = Cm(21.0)
        section.page_height = Cm(29.7)
        section.top_margin = Cm(2.0)
        section.bottom_margin = Cm(2.0)
        section.left_margin = Cm(2.5)
        section.right_margin = Cm(2.0)

        normal = self.doc.styles["Normal"]
        normal.font.name = "Times New Roman"
        normal.font.size = Pt(12)
        normal._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
        normal.paragraph_format.line_spacing = 1.15
        normal.paragraph_format.space_after = Pt(4)
        normal.paragraph_format.first_line_indent = Cm(1.25)
        normal.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

        for name, size, color in (
            ("Heading 1", 15, DARK),
            ("Heading 2", 13, DARK),
            ("Heading 3", 12, ACCENT),
        ):
            style = self.doc.styles[name]
            style.font.name = "Times New Roman"
            style._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
            style.font.size = Pt(size)
            style.font.bold = True
            style.font.color.rgb = color
            style.paragraph_format.first_line_indent = Cm(0)
            style.paragraph_format.space_before = Pt(12 if name == "Heading 1" else 8)
            style.paragraph_format.space_after = Pt(5)
            style.paragraph_format.keep_with_next = True
            style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT

        section.different_first_page_header_footer = True
        header = section.header.paragraphs[0]
        header.text = "ЛР 2 · Анализ сходства и оценка качества · Backend"
        header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        for run in header.runs:
            run.font.name = "Times New Roman"
            run.font.size = Pt(9)
            run.font.color.rgb = GREY
        _add_page_number(section.footer.paragraphs[0])

    def _cover(self) -> None:
        for _ in range(4):
            self.doc.add_paragraph()
        paragraph = self.doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run("Лабораторная работа № 2")
        run.font.name = "Times New Roman"
        run.font.size = Pt(24)
        run.font.bold = True
        run.font.color.rgb = DARK

        paragraph = self.doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run("Анализ сходства и оценка качества")
        run.font.name = "Times New Roman"
        run.font.size = Pt(18)
        run.font.bold = True

        paragraph = self.doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run("Траектория Backend · основной уровень + углубление")
        run.font.name = "Times New Roman"
        run.font.size = Pt(12)
        run.font.color.rgb = ACCENT

        for _ in range(6):
            self.doc.add_paragraph()

        for label, value in (
            ("Выполнил:", "студент группы М8О-204СВ-26 Мунтяну Алексей"),
            ("Дата:", "25.10.2026"),
            ("Версия отчёта:", "1.0 · git-тег lab-2"),
        ):
            paragraph = self.doc.add_paragraph()
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.first_line_indent = Cm(0)
            run = paragraph.add_run(label + " ")
            run.font.name = "Times New Roman"
            run.font.size = Pt(12)
            run.font.bold = True
            run = paragraph.add_run(value)
            run.font.name = "Times New Roman"
            run.font.size = Pt(12)

        self.doc.add_page_break()

    def h1(self, text: str) -> None:
        self.doc.add_paragraph(text, style="Heading 1")

    def h2(self, text: str) -> None:
        self.doc.add_paragraph(text, style="Heading 2")

    def h3(self, text: str) -> None:
        self.doc.add_paragraph(text, style="Heading 3")

    def p(self, text: str, *, bold_prefix: str | None = None) -> None:
        paragraph = self.doc.add_paragraph()
        if bold_prefix and text.startswith(bold_prefix):
            run = paragraph.add_run(bold_prefix)
            run.font.bold = True
            paragraph.add_run(text[len(bold_prefix) :])
        else:
            paragraph.add_run(text)

    def bullets(self, items: list[str]) -> None:
        for item in items:
            paragraph = self.doc.add_paragraph(item, style="List Bullet")
            paragraph.paragraph_format.first_line_indent = Cm(0)
            paragraph.paragraph_format.left_indent = Cm(0.75)
            paragraph.paragraph_format.space_after = Pt(2)
            for run in paragraph.runs:
                run.font.name = "Times New Roman"
                run.font.size = Pt(12)

    def numbered(self, items: list[str]) -> None:
        for index, item in enumerate(items, start=1):
            paragraph = self.doc.add_paragraph()
            paragraph.paragraph_format.first_line_indent = Cm(0)
            paragraph.paragraph_format.left_indent = Cm(0.75)
            paragraph.paragraph_format.space_after = Pt(3)
            run = paragraph.add_run(f"{index}. ")
            run.font.bold = True
            paragraph.add_run(item)

    def code(self, text: str) -> None:
        paragraph = self.doc.add_paragraph()
        paragraph.paragraph_format.first_line_indent = Cm(0)
        paragraph.paragraph_format.left_indent = Cm(0.6)
        paragraph.paragraph_format.space_before = Pt(4)
        paragraph.paragraph_format.space_after = Pt(6)
        paragraph.paragraph_format.line_spacing = 1.0
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p_pr = paragraph._p.get_or_add_pPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), "F2F4F7")
        p_pr.append(shd)
        run = paragraph.add_run(text)
        run.font.name = "Consolas"
        run._element.rPr.rFonts.set(qn("w:eastAsia"), "Consolas")
        run.font.size = Pt(8.5)

    def formula(self, text: str) -> None:
        paragraph = self.doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.first_line_indent = Cm(0)
        paragraph.paragraph_format.space_before = Pt(2)
        paragraph.paragraph_format.space_after = Pt(4)
        run = paragraph.add_run(text)
        run.font.name = "Times New Roman"
        run.font.size = Pt(12)
        run.font.italic = True

    def table(
        self,
        headers: list[str],
        rows: list[list[str]],
        widths: list[float],
        font_size: float = 10,
    ) -> None:
        table = self.doc.add_table(rows=1, cols=len(headers))
        table.style = "Table Grid"
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        header_cells = table.rows[0].cells
        for index, header in enumerate(headers):
            header_cells[index].text = ""
            paragraph = header_cells[index].paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.first_line_indent = Cm(0)
            run = paragraph.add_run(header)
            run.font.name = "Times New Roman"
            run.font.size = Pt(font_size)
            run.font.bold = True
            _set_cell_shading(header_cells[index], "DCE6F1")
            header_cells[index].width = Cm(widths[index])
        _set_repeat_header(table.rows[0])
        for row_values in rows:
            cells = table.add_row().cells
            for index, value in enumerate(row_values):
                cells[index].text = ""
                paragraph = cells[index].paragraphs[0]
                paragraph.paragraph_format.first_line_indent = Cm(0)
                paragraph.paragraph_format.space_after = Pt(1)
                paragraph.alignment = (
                    WD_ALIGN_PARAGRAPH.CENTER if index > 0 else WD_ALIGN_PARAGRAPH.LEFT
                )
                run = paragraph.add_run(value)
                run.font.name = "Times New Roman"
                run.font.size = Pt(font_size)
                cells[index].width = Cm(widths[index])
        self.doc.add_paragraph().paragraph_format.space_after = Pt(0)

    def image(self, path: Path, caption: str, width: float = 16.0) -> None:
        paragraph = self.doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.first_line_indent = Cm(0)
        paragraph.paragraph_format.keep_with_next = True
        run = paragraph.add_run()
        run.add_picture(str(path), width=Cm(width))
        caption_paragraph = self.doc.add_paragraph()
        caption_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        caption_paragraph.paragraph_format.first_line_indent = Cm(0)
        caption_paragraph.paragraph_format.keep_together = True
        run = caption_paragraph.add_run(caption)
        run.font.name = "Times New Roman"
        run.font.size = Pt(10)
        run.font.italic = True
        run.font.color.rgb = GREY


def build(metrics: dict, benchmark: dict) -> Report:
    report = Report()
    corpus = metrics["corpus"]
    methods = metrics["methods"]
    hybrid = methods["hybrid"]
    pipeline = benchmark["pipeline"]
    index_rows = benchmark["index_experiment"]

    report.h1("Содержание")
    contents = [
        "1. Цель и связь с ЛР 1",
        "2. Архитектура",
        "3. Учебный корпус",
        "4. Этап A: потоковый конвейер и baseline",
        "5. Сервис top-k, индекс и кеш",
        "6. Этап B: методы, порог и качество",
        "7. Производительность",
        "8. Проверки и тесты",
        "9. Воспроизводимость",
        "10. Ограничения и выводы",
        "11. Использование ИИ",
    ]
    for item in contents:
        paragraph = report.doc.add_paragraph(item)
        paragraph.paragraph_format.first_line_indent = Cm(0)
        paragraph.paragraph_format.left_indent = Cm(0.5)
        paragraph.paragraph_format.space_after = Pt(1)

    report.h1("1. Цель и связь с ЛР 1")
    report.p(
        "Цель работы — расширить сервис приёма сдач ЛР 1 анализом сходства: "
        "построить учебный корпус с происхождением примеров, реализовать "
        "потоковый конвейер признаков, сервис top-k, два сравнимых метода, "
        "эксперимент с порогом и матрицей ошибок, а также измерить "
        "производительность полного перебора и индексированного поиска."
    )
    report.p(
        "ЛР 1 дала модель Submission, Pydantic-схему входа, JSONL-источники, "
        "in-memory репозиторий и контракт анализатора. В ЛР 2 эти элементы не "
        "переписаны: добавлены family_id, version и provenance, код шаблона "
        "задания и новый пакет lab2. Пакет lab1 остаётся точкой входа приёма "
        "сдач, а lab2 использует его репозиторий и модели. Так сохраняется "
        "преемственность и не появляется второе независимое хранилище."
    )

    report.h1("2. Архитектура")
    report.image(FIGURES / "architecture.png", "Рисунок 1 — Слои решения и зависимости")
    report.p(
        "Сравнение отделено от хранения и транспорта. SimilarityService "
        "получает репозиторий и отображение заданий через конструктор, не "
        "читает файлы и не печатает JSON. CLI собирает зависимости в "
        "lab2.app.build_app, поэтому тесты подменяют хранилище и конфигурацию "
        "без запуска процесса. HTTP/ORM не добавлены: сервис готов к "
        "подключению API-адаптера без изменения доменной логики."
    )
    report.bullets(
        [
            "lab1 — приём, валидация, доменная модель, JSONL-источник, репозиторий.",
            "lab2.corpus — загрузка заданий, сдач и размеченных пар.",
            "lab2.tokenize, lab2.features — признаки без знания о хранилище.",
            "lab2.similarity — Jaccard, evidence и гибридный score.",
            "lab2.service — top-k, фильтр assignment_id, self-match, версии студента, кеш.",
            "lab2.index, lab2.cache — версионируемый индекс и LRU-кеш.",
            "lab2.cli — тонкий адаптер; доменная логика от него не зависит.",
        ]
    )

    report.h1("3. Учебный корпус")
    report.p(
        "Корпус синтетический и создан генератором scripts/generate_corpus.py. "
        "Использованы три задания (stats-basic, text-frequency, inventory) и "
        "десять семейств исходных решений. В каждом семействе три сдачи: "
        "оригинал, точная копия и вариант с переименованием идентификаторов и "
        "переформатированием через ast.unparse. Дополнительно добавлены "
        "повторная версия того же студента, пустая сдача и сдача с SyntaxError."
    )
    report.table(
        ["Показатель", "Значение"],
        [
            ["Сдач", str(corpus["submissions"])],
            ["Заданий", str(corpus["assignments"])],
            ["Семейств решений", f"{corpus['families']} (10 + 2 edge)"],
            ["Студентов", str(corpus["students"])],
            ["Размеченных пар", str(corpus["pairs"])],
            ["Пар tuning / evaluation", f"{corpus['tuning_pairs']} / {corpus['evaluation_pairs']}"],
            ["Пар с разрешённым шаблоном", str(corpus["template_pairs"])],
            ["Пар с derivation_relation=true", str(corpus["derivation_pairs"])],
            ["Неопределённых пар", str(corpus["undefined_pairs"])],
        ],
        [8.0, 6.0],
    )
    report.p(
        "Состав пар: 30 положительных внутри семейств; 6 пар tuning между "
        "семействами с общим шаблоном; 3 пары evaluation между независимыми "
        "семействами; 3 пары evaluation с общим шаблоном; 2 edge-пары. "
        "Семейства разделены между tuning и evaluation без пересечения — это "
        "проверяется загрузчиком validate_corpus и тестом."
    )
    report.p(
        "Метки derivation_relation и template_only описывают происхождение "
        "примера, а не вердикт. Точная копия и переименование — производные; "
        "общий шаблон — разрешённое совпадение; независимые решения — "
        "отрицательные пары. Корпус не содержит реальных работ студентов, "
        "поэтому абсолютные метрики на нём нельзя переносить на поток."
    )

    report.h1("4. Этап A: потоковый конвейер и baseline")
    report.h2("4.1. Чтение и память")
    report.p(
        "JSONLSource выдаёт по одной строке и закрывает файл через контекстный "
        "менеджер. load_submissions обрабатывает строки итеративно, добавляя "
        "сдачу в репозиторий сразу; весь исходный JSONL не загружается одним "
        "списком. Индекс признаков строится по одной сдаче. Полный индекс в "
        "памяти всё равно хранит признаки всех сдач — потоковость чтения не "
        "делает индекс константным по памяти."
    )
    report.h2("4.2. Токенизация и шаблон")
    report.p(
        "tokenize_code использует стандартный tokenize и исключает COMMENT, "
        "NL, NEWLINE, INDENT, DEDENT, ENCODING и ENDMARKER. Строковые "
        "литералы нормализуются по значению, чтобы кавычки не влияли на "
        "сравнение. Строки шаблона определяются по сигнатуре токенов строки, "
        "а не по точному тексту: переформатирование и смена кавычек не ломают "
        "распознавание. Для шаблона задания и allowed_templates строятся "
        "отдельные сигнатуры."
    )
    report.p(
        "Признаки двух видов: сырые (все значимые токены) и core (токены вне "
        "строк шаблона). Если объединение core-граммов пусто, возвращается "
        "score=null и статус insufficient_data. Если tokenize не справился, "
        "включается лексический запасной режим со статусом degraded; для "
        "SyntaxError AST-метод возвращает понятную ошибку, а token-метод "
        "продолжает работу."
    )
    report.h2("4.3. Token 3-граммы и Jaccard")
    report.p("Для последовательности токенов строятся множества 3-грамм. Сходство:")
    report.formula("J(A, B) = |A ∩ B| / |A ∪ B|")
    report.p(
        "Если объединение пусто — null. Для каждой общей 3-граммы "
        "запоминается строка первого вхождения; из них собираются диапазоны "
        "evidence. Шаблон учитывается отдельно: template_share = 1 − "
        "|core_shared| / |raw_shared|. При template_aware=true итоговый "
        "token-score считается по core-граммам."
    )
    report.h2("4.4. AST-метод")
    report.p(
        "ast.parse строит дерево; имена заменяются в порядке первого появления "
        "на v0, v1, …; затем сравниваются 3-граммы типов узлов с сохранением "
        "нормализованных имён и имён атрибутов. Узлы, целиком лежащие на "
        "строках шаблона, вырезаются вместе с поддеревом. Для evidence "
        "сравниваются нормализованные блоки функций и классов."
    )
    report.p(
        "Ограничения нормализации: она не понимает семантически эквивалентные "
        "переписывания (цикл → генератор, замена библиотеки), разные имена "
        "атрибутов и разные константы. Она устойчива к переименованию и "
        "форматированию, но не доказывает авторство."
    )
    report.h2("4.5. Self-match и повторные версии")
    report.p(
        "Сервис исключает саму сдачу и все сдачи того же студента из top-k, "
        "но возвращает их отдельным списком same_student_versions. Это не "
        "позволяет считать повторную версию плагиатом и не теряет её из "
        "аудита."
    )

    report.h1("5. Сервис top-k, индекс и кеш")
    report.p(
        "SimilarityService.compare берёт целевую сдачу, проверяет задание, "
        "оставляет только сдачи того же assignment_id, исключает self-match и "
        "по умолчанию другие версии того же студента, получает кандидатов из "
        "индекса или полного набора, считает точный score, сортирует и "
        "возвращает top-k. Флаг review_required = score ≥ threshold. Кеш "
        "хранит результат по ключу (hash сдачи, fingerprint конфигурации, "
        "assignment_id, top_k, mode, include_same_student)."
    )
    report.p(
        "Кеш — LRU с проверкой версии индекса. Если индекс обновился, запись "
        "считается устаревшей и удаляется; это проверено тестом. Ключ включает "
        "хеш сдачи и конфигурацию анализатора, поэтому изменение метода, "
        "порога или шаблона не даёт ложного попадания."
    )
    report.h2("5.1. Углубление: версионируемый индекс")
    report.p(
        "TokenIndex хранит отображение submission_id → core-граммы, обратные "
        "postings грамма → множество submission_id и document frequency для "
        "отсечения слишком частых грамм. add, remove и update увеличивают "
        "версию; update удаляет старые postings и добавляет новые, не "
        "пересобирая индекс целиком. Кандидаты выбираются по редким граммам "
        "(max_df_ratio=0.25); если общих информативных грамм нет, включается "
        "консервативный откат ко всем документам, чтобы не терять recall. "
        "Индекс не заменяет точное сравнение: Jaccard всегда пересчитывается "
        "на кандидатах."
    )

    report.h1("6. Этап B: методы, порог и качество")
    report.p(
        "Сравнивались четыре конфигурации на одном eval-наборе: token (core "
        "3-граммы), ast (нормализованное AST), hybrid (максимум из token и "
        "ослабленного AST: max(token, ast × (0.70 + 0.30 × token))) и "
        "token_raw (сырые 3-граммы без вычитания шаблона, диагностический "
        "baseline). Порог выбирался на tuning перебором 0.00…1.00 с шагом "
        "0.01 по максимуму F1; при равенстве предпочитались precision и "
        "близость к 0.55."
    )
    rows = []
    for name in ("token", "ast", "hybrid", "token_raw"):
        item = methods[name]
        tuning = item["tuning"]
        evaluation = item["evaluation"]
        rows.append(
            [
                name,
                f"{item['threshold']:.2f}",
                f"{tuning['precision']:.3f}/{tuning['recall']:.3f}/{tuning['f1']:.3f}",
                f"{evaluation['precision']:.3f}/{evaluation['recall']:.3f}/{evaluation['f1']:.3f}",
                str(evaluation["undefined"]),
            ]
        )
    report.table(
        ["Метод", "Порог", "Tuning P/R/F1", "Eval P/R/F1", "Undefined"],
        rows,
        [2.5, 1.4, 4.7, 4.7, 1.8],
        font_size=9,
    )
    report.p(
        f"Матрица ошибок hybrid на eval ({corpus['evaluation_pairs']} пар): "
        f"TP={hybrid['evaluation']['tp']}, FP={hybrid['evaluation']['fp']}, "
        f"TN={hybrid['evaluation']['tn']}, FN={hybrid['evaluation']['fn']}. "
        f"Одна пара из TN не определена (пустая сдача), поэтому "
        f"undefined_share = {hybrid['evaluation']['undefined_share']:.2%}."
    )
    report.image(
        FIGURES / "score_distribution.png",
        "Рисунок 2 — Распределение hybrid-сходства по типам пар",
    )
    report.image(
        FIGURES / "threshold_curve.png",
        "Рисунок 3 — Precision, recall и F1 при переборе порога",
    )

    report.h2("6.1. Разбор ошибок")
    report.p(
        "Итоговый hybrid на eval ошибок не дал. Это не доказывает качество на "
        "реальном потоке: корпус синтетический, а положительные и "
        "отрицательные примеры разделены большим зазором (минимум "
        "положительных 0.749, максимум отрицательных 0.194). Содержательный "
        "разбор ниже относится к базовым методам; именно их ошибки мотивируют "
        "hybrid и шаблонно-зависимый порог."
    )
    report.numbered(
        [
            "pair-008, token_raw, FN. Переименованная производная сдачи f03 "
            "получила raw-сходство 0.192 при пороге 0.36. Порог настраивался "
            "на семействах с шаблоном, где raw-оценки выше; на семействе без "
            "шаблона тот же порог пропускает производную. AST даёт 1.0, "
            "hybrid — 0.749, поэтому пара обнаруживается.",
            "pair-031, token_raw, FP. Две разные сдачи f01 и f02 имеют "
            "raw-сходство 0.371 при пороге 0.36. Совпадение почти целиком "
            "объясняется общим шаблоном: core token-score 0.117, AST 0.089, "
            "template_share=0.786. Это типичный ложный вызов на разрешённом "
            "каркасе.",
            "pair-034, token, FP. Пара f08/f09 с общим шаблоном получила core "
            "token-score 0.194 при низком пороге 0.16. Остаточное сходство "
            "каркаса всё ещё выше порога; hybrid с порогом 0.55 даёт 0.194 и "
            "не поднимает сигнал.",
            "pair-043, insufficient_data. Пустая сдача не имеет признаков; "
            "score null, статус insufficient_data, сигнал не поднимается. "
            "Пара учтена в доле неопределённых, а не молча выброшена.",
            "pair-044, degraded. При SyntaxError AST недоступен, token-метод "
            "даёт 0.011, статус degraded, предупреждение содержит строку "
            "ошибки. Сервис не падает и не выдаёт ложный высокий балл.",
        ]
    )
    report.p(
        "Отдельно важно, что token-метод на eval формально идеален, но его "
        "запас мал: положительная pair-008 имеет token=0.162 при пороге 0.16, "
        "то есть запас около 0.002. Небольшой сдвиг корпуса или шаблона "
        "ломает это решение. Hybrid с порогом 0.55 имеет запас 0.555 до "
        "ближайшей отрицательной пары, поэтому выбран он."
    )

    report.h1("7. Производительность")
    report.h2("7.1. Профилирование конвейера")
    report.p(
        "Синтетические нагрузки 100/1000/5000 записей, по три прогона, seed "
        "20261025. Измерялись wall time и пиковая память tracemalloc для "
        "чтения, Pydantic-валидации и извлечения token-признаков."
    )
    report.table(
        ["Записей", "Медиана, мс", "Среднее, мс", "σ, мс", "Пик памяти, МБ"],
        [
            [
                str(item["records"]),
                f"{item['median_ms']:.2f}",
                f"{item['mean_ms']:.2f}",
                f"{item['stdev_ms']:.2f}",
                f"{item['median_peak_mb']:.2f}",
            ]
            for item in pipeline
        ],
        [2.5, 3.3, 3.3, 2.7, 4.0],
    )
    report.image(
        FIGURES / "scaling.png",
        "Рисунок 4 — Время и пиковая память конвейера",
        width=14.5,
    )
    report.p(
        "Время растёт почти линейно; память на 5000 записей заметно выше "
        "линейной из-за хранения моделей, признаков и кеша признаков. Это "
        "верхняя оценка для in-memory реализации, а не для БД."
    )

    report.h2("7.2. Полный перебор и индекс")
    report.p(
        "Запросы top-5, 8 запросов на размер, три повтора, max_df_ratio=0.25."
    )
    report.table(
        [
            "Записей",
            "Перебор, мс",
            "Индекс, мс",
            "Ускорение",
            "Сокращ. %",
            "Recall@5",
            "Recall знач.",
        ],
        [
            [
                str(item["records"]),
                f"{item['median_full_ms']:.3f}",
                f"{item['median_indexed_ms']:.3f}",
                f"{item['speedup']:.2f}×",
                f"{item['mean_candidate_reduction']:.1%}",
                f"{item['mean_recall_at_5']:.3f}",
                f"{item['mean_recall_relevant']:.3f}",
            ]
            for item in index_rows
        ],
        [1.7, 2.2, 2.2, 2.1, 2.1, 2.1, 2.2],
        font_size=9,
    )
    report.image(
        FIGURES / "scan_vs_index.png",
        "Рисунок 5 — Время top-5 и эффект индекса",
    )
    report.p(
        "Строгий recall@5 ниже единицы потому, что полный top-5 часто "
        "добирается парами с околонулевым сходством, а индекс возвращает "
        "только реально похожих кандидатов и не добивает список «мусором». "
        "Recall значимых кандидатов (score ≥ 0.55) равен 1.0 на всех "
        "размерах: индекс не потерял ни одного релевантного кандидата, но "
        "сократил выдачу."
    )
    report.p(
        "Индекс на 5000 записей: 18.09 МБ оценочной памяти, 369 407 postings, "
        "7 258 мс на построение. Построение индекса дороже одного запроса и "
        "окупается при повторных запросах; для одноразового сравнения полный "
        "перебор может быть дешевле."
    )

    report.h1("8. Проверки и тесты")
    report.p("Все 61 тест проходят командой python -m pytest -q. Покрыты:")
    report.bullets(
        [
            "контракты корпуса: объём, происхождение, разные студенты, split без пересечения семейств, шаблонные пары;",
            "token/AST признаки, комментарии, шаблон, пустой код, SyntaxError;",
            "точная копия, переименование, общий шаблон, evidence;",
            "top-k, фильтр задания, self-match, повторная версия студента;",
            "полный и индексированный режимы, кеш, устаревание при обновлении индекса;",
            "версии индекса, postings, откат при отсутствии кандидатов;",
            "метрики, порог, отчёт оценки, CLI.",
        ]
    )

    report.h1("9. Воспроизводимость")
    report.code(
        "python -m pip install -e \".[dev]\"\n"
        "python scripts/generate_corpus.py\n"
        "python -m pytest -q\n"
        "python -m lab2.cli evaluate --reports reports\n"
        "python -m lab2.cli benchmark --sizes 100,1000,5000 --repeats 3 --reports reports\n"
        "python scripts/build_charts.py"
    )
    report.p(
        "Результаты экспериментов сохранены в reports/metrics.json и "
        "reports/benchmark.json; графики — в reports/figures. Версия отчёта "
        "1.0, тег lab-2; промежуточный тег stage-a отмечает этап A."
    )

    report.h1("10. Ограничения и выводы")
    report.bullets(
        [
            "Score не доказывает нарушение. Это сигнал для ручного разбора; "
            "совпадение шаблона, типового решения или переименования не "
            "является вердиктом. review_required отделён от решения о санкции.",
            "Утечка семейств. Tuning и evaluation разделены по family_id; "
            "производные одной работы не попадают в оба набора. Это "
            "проверяется программно; без такого разделения оценка была бы "
            "завышена.",
            "Малый синтетический корпус. 44 пары и 10 семейств недостаточны, "
            "чтобы утверждать качество на реальном потоке. Метрики 1.0 — "
            "свойство контролируемого корпуса, а не обещание для реальных "
            "студентов.",
            "Порог не переносится автоматически. token-порог 0.16 почти не "
            "имеет запаса; token_raw ошибается на смене доли шаблона. Порог "
            "нужно пересматривать на целевом распределении.",
            "AST-нормализация ограничена. Семантические переписывания, смена "
            "библиотек и структуры данных могут не обнаруживаться.",
            "Индекс in-memory. 5000 записей — не предел, но память и "
            "построение индекса растут; для продуктивного хранения нужна "
            "внешняя БД и персистентный индекс.",
            "HTTP/ORM не реализованы. Это соответствует основному варианту "
            "Backend: сервис отделён от будущего API, но API-адаптер ещё не "
            "добавлен.",
        ]
    )
    report.p(
        "Вывод: цель работы достигнута. Реализованы корпус с происхождением, "
        "два сравнимых метода, top-k сервис, версионируемый индекс, кеш с "
        "инвалидированием, метрики и профилирование. Основной результат — не "
        "«идеальные» 1.0 на синтетике, а воспроизводимый способ отделять "
        "шаблон от происхождения, объяснять score evidence и измерять цену "
        "индекса вместе с потерей recall."
    )

    report.h1("11. Использование ИИ")
    report.p(
        "ИИ применялся как помощник при проектировании, генерации "
        "синтетического корпуса, написании кода, тестов и текста отчёта. Все "
        "результаты проверены запуском тестов и экспериментов; реальные "
        "работы студентов, токены и персональные данные не использовались. "
        "Подробнее — в AI_USAGE.md."
    )
    return report


def main() -> None:
    metrics = json.loads((REPORTS / "metrics.json").read_text(encoding="utf-8"))
    benchmark = json.loads((REPORTS / "benchmark.json").read_text(encoding="utf-8"))
    report = build(metrics, benchmark)
    output = REPORTS / "lab2-report.docx"
    report.doc.save(output)
    print(output)


if __name__ == "__main__":
    main()
