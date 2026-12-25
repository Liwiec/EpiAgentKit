# 把整理好的数据写成一份供程序读取的 CSV 和一份供研究者审阅的 Excel。
# 需要 openxlsx。data 与 dictionary 为数据框，stem 为不含扩展名的路径，keys 为编号列的英文名。
# dictionary 中 review_only 为 TRUE 的变量只写入 Excel。extra 为附加工作表：list(工作表名 = 数据框)。

OVERVIEW_FROM <- 31L # 变量达到此数时加入类别总览
KEY_COLOR <- "#D9D9D9"
GROUP_COLORS <- paste0("#", c(
  "BDD7EE", "E2C48D", "FFE699", "F8CBAD", "C6E0B4", "D9C3EC", "FFB3B3", "A9E3DD",
  "F4E04D", "9DC3E6", "F4B183", "F7B6D2", "A9D18E", "FF9F9F", "FFD966", "B4C7F7",
  "D5B8A0", "8FD9F0", "E6E08A", "C5A3D9", "C9D3DC", "8CD6A8"
))

write_research_data <- function(data, dictionary, stem, keys, extra = list()) {
  about <- research_arrange(data, dictionary, keys)
  data <- research_values(as.data.frame(data)[about$name])
  groups <- unique(about$group)
  colors <- c(KEY_COLOR, rep_len(GROUP_COLORS, length(groups) - 1L))
  names(colors) <- groups
  is_key <- about$name %in% keys
  sheets <- unique(about$sheet[!is_key])
  if (!length(sheets)) sheets <- "数据"
  dir.create(dirname(stem), recursive = TRUE, showWarnings = FALSE)

  book <- openxlsx::createWorkbook()
  openxlsx::modifyBaseFont(book, fontSize = 10, fontName = "微软雅黑")
  if (nrow(about) >= OVERVIEW_FROM) research_overview(book, about, colors, length(sheets) > 1L)
  research_variables(book, about, colors, data, length(sheets) > 1L)
  for (sheet in sheets) {
    shown <- is_key | about$sheet == sheet
    research_sheet(book, sheet, about[shown, ], colors, data[shown], length(keys))
  }
  for (title in names(extra)) research_extra(book, title, extra[[title]])
  # openxlsx 会登记并不存在的绘图文件，openpyxl 因此无法读取，保存前去掉
  book$worksheets_rels <- lapply(book$worksheets_rels, function(x) x[!grepl("drawing", x, ignore.case = TRUE)])
  paths <- paste0(stem, c(".csv", ".xlsx"))
  openxlsx::saveWorkbook(book, paths[2], overwrite = TRUE)

  data <- data[!about$review_only]
  is_time <- vapply(data, inherits, logical(1), "POSIXct")
  data[is_time] <- lapply(data[is_time], format, "%Y-%m-%d %H:%M:%S")
  connection <- file(paths[1], "wb")
  on.exit(close(connection))
  writeBin(as.raw(c(0xEF, 0xBB, 0xBF)), connection) # 使 Excel 正确识别中文
  is_text <- vapply(data, is.character, logical(1))
  data[is_text] <- lapply(data[is_text], enc2utf8)
  utils::write.table(data, connection, sep = ",", na = "", row.names = FALSE, qmethod = "double", fileEncoding = "")
  invisible(paths)
}

# 核对变量说明，编号列在最前，同一工作表内同类变量相邻
research_arrange <- function(data, dictionary, keys) {
  about <- as.data.frame(dictionary, stringsAsFactors = FALSE)
  if (!nrow(data)) stop("数据没有记录")
  if (!"sheet" %in% names(about)) about$sheet <- "数据"
  about$sheet[is.na(about$sheet) | about$sheet == ""] <- "数据"
  for (field in setdiff(c("unit", "note"), names(about))) about[[field]] <- NA_character_
  review_only <- if ("review_only" %in% names(about)) as.logical(about$review_only) else rep(FALSE, nrow(about))
  about$review_only <- NULL
  about[] <- lapply(about, function(x) replace(as.character(x), !is.na(x) & x == "", NA))
  required <- about[c("name", "label", "group")]
  if (anyNA(required)) stop("变量说明缺少英文列名、中文名或类别")
  if (anyDuplicated(about$name)) stop("英文列名重复：", toString(unique(about$name[duplicated(about$name)])))
  different <- c(setdiff(about$name, names(data)), setdiff(names(data), about$name))
  if (length(different)) stop("数据与变量说明不一致：", toString(different))
  if (length(setdiff(keys, about$name))) stop("编号列不存在：", toString(setdiff(keys, about$name)))
  is_key <- about$name %in% keys
  about$review_only <- review_only %in% TRUE
  if (all(about$review_only[is_key])) stop("至少一个编号列须写入 CSV，才能与 Excel 对应")
  repeated <- duplicated(data.frame(ifelse(is_key, "", about$sheet), about$label))
  if (any(repeated)) stop("中文变量名重复：", toString(unique(about$label[repeated])))
  about$sheet[is_key] <- if (length(unique(about$sheet[!is_key])) > 1L) "各数据表" else "数据"
  id <- paste(about$sheet, about$group, sep = "\r")
  position <- order(!is_key, match(about$name, keys), match(about$sheet, unique(about$sheet)), match(id, unique(id)))
  about[position, c("name", "label", "group", "unit", "note", "sheet", "review_only")]
}

# 分类变量写标签，逻辑值写 0/1，时间按原有钟点写出
research_values <- function(data) {
  data[] <- lapply(data, function(x) {
    if (is.factor(x)) x <- as.character(x)
    if (is.logical(x)) x <- as.integer(x)
    if (is.character(x)) x[!is.na(x) & x == ""] <- NA
    if (inherits(x, "POSIXt")) x <- as.POSIXct(format(x, "%Y-%m-%d %H:%M:%S"), tz = "UTC")
    x
  })
  data
}

research_fill <- function(book, sheet, colors, groups, columns, bold = integer(), center = integer(), percent = integer()) {
  for (group in unique(groups)) {
    rows <- which(groups == group) + 1L
    style <- openxlsx::createStyle(fgFill = colors[[group]], border = "TopBottomLeftRight", borderColour = "#BFBFBF",
                                   valign = "center", wrapText = TRUE)
    openxlsx::addStyle(book, sheet, style, rows, columns, gridExpand = TRUE)
  }
  rows <- seq_along(groups) + 1L
  add <- function(style, cols) if (length(cols)) openxlsx::addStyle(book, sheet, style, rows, cols, gridExpand = TRUE, stack = TRUE)
  add(openxlsx::createStyle(textDecoration = "bold"), bold)
  add(openxlsx::createStyle(halign = "center"), center)
  # 用内置百分比格式；自定义格式会与时间列的格式编号冲突，使比例显示为日期
  add(openxlsx::createStyle(numFmt = "PERCENTAGE"), percent)
}

research_head <- function() {
  openxlsx::createStyle(textDecoration = "bold", halign = "center", valign = "center", wrapText = TRUE,
                        border = "TopBottomLeftRight", borderColour = "#BFBFBF")
}

research_overview <- function(book, about, colors, show_sheet) {
  id <- paste(about$sheet, about$group, sep = "\r")
  runs <- rle(id)
  first <- cumsum(c(1L, runs$lengths))[seq_along(runs$lengths)]
  table <- data.frame(所在表 = about$sheet[first], 类别 = about$group[first], 变量数 = runs$lengths, 包含的变量 = mapply(
    function(from, n) {
      labels <- about$label[seq(from, length.out = n)]
      paste0(paste(utils::head(labels, 12), collapse = "、"), if (n > 12) sprintf(" 等 %d 个", n))
    }, first, runs$lengths
  ))
  if (!show_sheet) table <- table[-1]
  openxlsx::addWorksheet(book, "类别总览")
  openxlsx::writeData(book, "类别总览", table, headerStyle = research_head())
  openxlsx::setColWidths(book, "类别总览", seq_along(table), c(if (show_sheet) 16, 27, 9, 110))
  research_fill(book, "类别总览", colors, about$group[first], seq_along(table), bold = 1L + show_sheet, center = 2L + show_sheet)
}

research_variables <- function(book, about, colors, data, show_sheet) {
  ones <- vapply(data, function(x) {
    if (is.numeric(x) && !all(is.na(x)) && all(x %in% c(0, 1, NA))) mean(x, na.rm = TRUE) else NA_real_
  }, numeric(1))
  table <- data.frame(
    所在表 = about$sheet, 类别 = about$group, 变量 = about$label, 英文列名 = ifelse(about$review_only, "不写入 CSV", about$name), 单位 = about$unit, 说明 = about$note,
    有值比例 = colMeans(!is.na(data)), 取值为1的比例 = ones
  )
  if (!show_sheet) table <- table[-1]
  openxlsx::addWorksheet(book, "变量说明")
  openxlsx::writeData(book, "变量说明", table, headerStyle = research_head(), withFilter = TRUE)
  openxlsx::setColWidths(book, "变量说明", seq_along(table), c(if (show_sheet) 16, 27, 36, 30, 13, 72, 11, 13))
  openxlsx::freezePane(book, "变量说明", firstActiveRow = 2, firstActiveCol = 3 + show_sheet)
  research_fill(book, "变量说明", colors, about$group, seq_along(table), bold = 2L + show_sheet,
                center = c(4L, 6L, 7L) + show_sheet, percent = c(6L, 7L) + show_sheet)
}

# 汇总、待核对记录等附加表，表头加粗，不着色
research_extra <- function(book, title, table) {
  table <- research_values(as.data.frame(table, check.names = FALSE))
  openxlsx::addWorksheet(book, title)
  openxlsx::writeData(book, title, table, headerStyle = research_head(), borders = "all", borderColour = "#BFBFBF")
  openxlsx::addStyle(book, title, openxlsx::createStyle(valign = "center", wrapText = TRUE), seq_len(nrow(table)) + 1L,
                     seq_along(table), gridExpand = TRUE, stack = TRUE)
  openxlsx::setColWidths(book, title, seq_along(table), research_widths(table))
  openxlsx::freezePane(book, title, firstRow = TRUE)
}

research_widths <- function(data) {
  widths <- vapply(data, function(x) max(0L, nchar(as.character(utils::head(x, 200))), na.rm = TRUE), numeric(1))
  pmin(pmax(14, widths + 2), 30)
}

research_sheet <- function(book, sheet, about, colors, data, key_count) {
  columns <- seq_along(data)
  last_row <- nrow(data) + 2L
  has_unit <- !is.na(about$unit) & about$unit != ""
  heads <- rbind(about$group, paste0(about$label, ifelse(has_unit, paste0("\n（", about$unit, "）"), "")))
  openxlsx::addWorksheet(book, sheet)
  openxlsx::writeData(book, sheet, as.data.frame(heads), colNames = FALSE)
  openxlsx::writeData(book, sheet, data, startRow = 3, colNames = FALSE)
  openxlsx::setColWidths(book, sheet, columns, research_widths(data))
  openxlsx::setRowHeights(book, sheet, 1:2, c(32, 64))
  openxlsx::freezePane(book, sheet, firstActiveRow = 3, firstActiveCol = key_count + 1)
  # addFilter() 只登记表头一行，这里写明完整的数据范围
  filter_range <- sprintf("A2:%s%d", openxlsx::int2col(length(data)), last_row)
  book$worksheets[[length(book$worksheets)]]$autoFilter <- sprintf('<autoFilter ref="%s"/>', filter_range)
  runs <- rle(about$group)
  end <- cumsum(runs$lengths)
  for (i in seq_along(end)) {
    cols <- seq(end[i] - runs$lengths[i] + 1L, end[i])
    color <- colors[[runs$values[i]]]
    head_style <- research_head()
    head_style$fill <- openxlsx::createStyle(fgFill = color)$fill
    openxlsx::addStyle(book, sheet, head_style, 1:2, cols, gridExpand = TRUE)
    openxlsx::conditionalFormatting(book, sheet, cols, 3:last_row, style = openxlsx::createStyle(bgFill = color),
                                    rule = sprintf("LEN(%s3)>0", openxlsx::int2col(cols[1])))
  }
}
