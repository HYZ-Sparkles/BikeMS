// 同济大学理工类课程设计报告 Typst 排版模板
// 遵循 GB/T 8567—2006、GB/T 7714—2015 与同济大学本科课程设计排版规范

#let navy = rgb("#000000")
#let slate = rgb("#000000")
#let light-bg = rgb("#F8FAFC")
#let border-gray = rgb("#CBD5E1")

// 正文右上角标引用（GB/T 7714—2015 顺序编码制）
#let cref(n) = super[#text(font: "Times New Roman", size: 9pt)[[#n]]]

// 标准化三线表组件
#let three-line-table(columns: auto, align: auto, header: (), ..rows) = {
  set text(font: ("Times New Roman", "SimSun"), size: 9.5pt)
  set par(leading: 0.65em, first-line-indent: 0pt, justify: false)
  let col-count = if type(columns) == array { columns.len() } else if type(columns) == int { columns } else { header.len() }
  table(
    columns: columns,
    align: if align == auto { (center + horizon,) * col-count } else { align },
    stroke: none,
    inset: (x: 5pt, y: 4.5pt),
    table.hline(stroke: 1.4pt + black),
    table.header(
      ..header.map(h => text(weight: "bold", font: ("Times New Roman", "SimHei"), size: 9.5pt)[#h]),
      table.hline(stroke: 0.75pt + black),
    ),
    ..rows.pos().flatten(),
    table.hline(stroke: 1.4pt + black),
  )
}

// 带语言标签的代码块
#let code-block(lang: "", breakable: true, code) = {
  block(
    width: 100%,
    breakable: breakable,
    inset: (x: 10pt, y: 7pt),
    fill: light-bg,
    stroke: (left: 2.5pt + navy, rest: 0.5pt + border-gray),
    radius: (right: 3pt),
  )[
    #if lang != "" [
      #place(top + right, dy: -2pt)[
        #text(font: "Consolas", size: 8pt, fill: slate, weight: "bold")[#upper(lang)]
      ]
    ]
    #set text(font: ("Consolas", "SimSun"), size: 8.8pt)
    #set par(leading: 0.58em, first-line-indent: 0pt, justify: false)
    #raw(code, lang: lang, block: true)
  ]
}

// 带边框的运行界面截图封装
#let ui-shot(path, width: 88%) = {
  box(
    stroke: 0.6pt + border-gray,
    radius: 3pt,
    clip: true,
  )[#image(path, width: width)]
}

// 报告主模板
#let tongji-report(
  title: "",
  subtitle: "",
  university: "同 济 大 学",
  college: "计算机科学与技术学院",
  course: "数据库系统原理课程设计",
  major: "数据科学与大数据技术",
  student-id: "2452214",
  author: "霍宇哲",
  advisor: "李文根",
  date: "2026 年 12 月",
  logo: none,
  abstract-text: [],
  keywords: (),
  body,
) = {
  set document(title: title, author: author)

  // 全局页面设置（A4，同济理工科标准页边距）
  set page(
    paper: "a4",
    margin: (top: 2.5cm, bottom: 2.4cm, left: 2.6cm, right: 2.6cm),
    header: context {
      let pg = here().page()
      let on-page = query(selector(heading.where(level: 1))).filter(h => h.location().page() == pg)
      let prev = query(selector(heading.where(level: 1)).before(here()))
      if on-page.len() > 0 or prev.len() > 0 {
        let cur = if on-page.len() > 0 { on-page.first().body } else { prev.last().body }
        set text(font: ("Times New Roman", "SimSun"), size: 9pt, fill: slate)
        grid(
          columns: (1fr, 1fr),
          align(left)[同济大学数据库系统原理课程设计报告],
          align(right)[#cur],
        )
        v(-6pt)
        line(length: 100%, stroke: 0.5pt + slate)
      }
    },
    footer: context {
      if here().page() > 1 {
        set align(center)
        set text(font: "Times New Roman", size: 9.5pt)
        counter(page).display()
      }
    },
  )

  // 正文默认字体与段落
  set text(
    font: ("Times New Roman", "SimSun"),
    size: 11.5pt,
    lang: "zh",
    region: "cn",
  )
  set par(
    leading: 0.85em,
    spacing: 0.85em,
    first-line-indent: (amount: 2em, all: true),
    justify: true,
  )

  // 阿拉伯数字分级标题编号（不带尾点，序号后空一格）
  set heading(numbering: "1.1.1")

  show heading.where(level: 1): it => {
    // 每进入一级章节重置图、表、公式计数器（实现按章编号）
    counter(figure.where(kind: image)).update(0)
    counter(figure.where(kind: table)).update(0)
    counter(math.equation).update(0)
    v(1.0em, weak: true)
    block(breakable: false, spacing: 0.7em)[
      #set text(font: ("Times New Roman", "SimHei"), size: 15pt, weight: "bold", fill: navy)
      #set par(first-line-indent: 0pt)
      #if it.numbering != none {
        counter(heading).display(it.numbering)
        h(0.6em)
      }
      #it.body
    ]
  }

  show heading.where(level: 2): it => {
    v(1.0em, weak: true)
    block(breakable: false, spacing: 0.8em)[
      #set text(font: ("Times New Roman", "SimHei"), size: 13pt, weight: "bold", fill: black)
      #set par(first-line-indent: 0pt)
      #if it.numbering != none {
        counter(heading).display(it.numbering)
        h(0.5em)
      }
      #it.body
    ]
  }

  show heading.where(level: 3): it => {
    v(1.0em, weak: true)
    block(breakable: false, spacing: 0.8em)[
      #set text(font: ("Times New Roman", "SimHei"), size: 11.5pt, weight: "bold", fill: slate)
      #set par(first-line-indent: 0pt)
      #if it.numbering != none {
        counter(heading).display(it.numbering)
        h(0.45em)
      }
      #it.body
    ]
  }

  // 图、表按章编号：图 X-Y 在下方居中，表 X-Y 在上方居中，序号后空一格
  set figure(
    numbering: n => {
      let ch = counter(heading).get().first()
      str(ch) + "-" + str(n)
    },
    gap: 0.55em,
  )
  set figure.caption(separator: " ")

  show figure: set block(above: 0.95em, below: 0.95em)

  show figure.where(kind: table): set figure(supplement: [表])
  show figure.where(kind: table): set figure.caption(position: top)
  show figure.where(kind: table): set block(breakable: true)

  show figure.where(kind: image): set figure(supplement: [图])
  show figure.where(kind: image): set figure.caption(position: bottom)

  show figure.caption: it => {
    set text(font: ("Times New Roman", "SimHei"), size: 10pt, fill: black)
    set par(first-line-indent: 0pt, leading: 0.6em)
    block(sticky: true, width: 100%)[#align(center)[#it]]
  }

  // 公式按章编号 (X-Y) 右对齐
  set math.equation(
    numbering: n => {
      let ch = counter(heading).get().first()
      "(" + str(ch) + "-" + str(n) + ")"
    },
    number-align: right + horizon,
  )

  // ============================================================
  // 1. 封面（同济大学课程设计标准封面）
  // ============================================================
  page(header: none, footer: none)[
    #set par(first-line-indent: 0pt)
    #align(center)[
      #v(1.6cm)
      #text(font: "SimHei", size: 28pt, weight: "bold", fill: navy, tracking: 6pt)[#university]
      #v(0.35cm)
      #text(font: "SimHei", size: 16pt, fill: slate, tracking: 2pt)[#college]
      #v(0.5cm)
      #line(length: 100%, stroke: 1.5pt + navy)
      #v(0.45cm)
      #text(font: "SimHei", size: 18pt, weight: "bold", fill: black, tracking: 2pt)[#course]
      #v(1.0cm)
      #if logo != none [
        #image(logo, width: 3.6cm)
        #v(0.7cm)
      ]
      #text(font: ("Times New Roman", "SimHei"), size: 22pt, weight: "bold", fill: navy)[#title]
      #if subtitle != "" [
        #v(0.3cm)
        #text(font: ("Times New Roman", "SimSun"), size: 13pt, fill: slate)[#subtitle]
      ]
      #v(2.2cm)
      #box(width: 68%)[
        #set text(font: ("Times New Roman", "SimSun"), size: 13pt)
        #table(
          columns: (32%, 68%),
          stroke: (x, y) => if x == 1 { (bottom: 0.75pt + black) } else { none },
          inset: (x: 6pt, y: 9pt),
          align: (right + bottom, center + bottom),
          [#text(font: "SimHei")[专　　业：]], [#major],
          [#text(font: "SimHei")[学　　号：]], [#student-id],
          [#text(font: "SimHei")[姓　　名：]], [#author],
          [#text(font: "SimHei")[指导教师：]], [#advisor],
          [#text(font: "SimHei")[完成日期：]], [#date],
        )
      ]
      #v(1fr)
      #v(0.6cm)
    ]
  ]

  // ============================================================
  // 2. 摘要与目录（罗马数字页码）
  // ============================================================
  counter(page).update(1)
  set page(numbering: "I")

  // 摘要页
  {
    v(0.6cm)
    align(center)[
      #text(font: "SimHei", size: 16pt, weight: "bold", fill: navy)[摘　要]
    ]
    v(0.6cm)
    abstract-text
    v(0.8cm)
    par(first-line-indent: 0pt)[
      #text(font: "SimHei", weight: "bold")[关键词：]
      #keywords.join("；")
    ]
  }

  pagebreak()

  // 自动目录（紧凑排版，确保单页完整呈现）
  {
    set par(leading: 0.52em, spacing: 0.35em, first-line-indent: 0pt)
    show outline.entry.where(level: 1): it => {
      v(0.28em, weak: true)
      text(font: ("Times New Roman", "SimHei"), size: 10.8pt, weight: "bold", fill: navy)[#it]
    }
    show outline.entry.where(level: 2): it => {
      text(font: ("Times New Roman", "SimSun"), size: 9.8pt)[#it]
    }
    show outline.entry.where(level: 3): it => {
      text(font: ("Times New Roman", "SimSun"), size: 9.2pt, fill: slate)[#it]
    }
    align(center)[
      #text(font: "SimHei", size: 16pt, weight: "bold", fill: navy)[目　录]
    ]
    v(0.35cm)
    outline(
      title: none,
      depth: 3,
      indent: 1.4em,
    )
  }

  pagebreak()

  // ============================================================
  // 3. 正文（阿拉伯数字页码，从 1 开始）
  // ============================================================
  counter(page).update(1)
  set page(numbering: "1")

  body
}
