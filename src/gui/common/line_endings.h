#pragma once

#include <QByteArray>
#include <QString>

// The editors keep text with '\n' line ends and write files back with the
// line end they had when they were opened, so that saving a CRLF design
// on Linux or macOS does not rewrite every line.
namespace LineEndings {

// "\r\n" on Windows, "\n" elsewhere: the line end of new files.
QString native();

// The most frequent line end of `bytes` ("\r\n", "\n" or "\r"); native()
// when the bytes have none.
QString detect(const QByteArray &bytes);

// `text` as Latin-1 bytes with `ending` line ends (any CR LF or lone CR in
// `text` counts as a line end too).
QByteArray encode(const QString &text, const QString &ending);

} // namespace LineEndings
