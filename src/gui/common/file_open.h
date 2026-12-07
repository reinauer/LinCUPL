// SPDX-License-Identifier: BSD-2-Clause
#pragma once

#include <QFileOpenEvent>
#include <QObject>
#include <QStringList>
#include <functional>
#include <utility>

// Finder can send file-open events while QApplication is starting. Keep
// them until the main window is ready, then deliver later events directly.
class FileOpenHandler final : public QObject {
public:
    explicit FileOpenHandler(QObject *application) : QObject(application) {
        application->installEventFilter(this);
    }

    void setHandler(std::function<void(const QString &)> handler) {
        handler_ = std::move(handler);
        const QStringList pending = std::exchange(pending_, {});
        for (const auto &path : pending) handler_(path);
    }

protected:
    bool eventFilter(QObject *, QEvent *event) override {
        if (event->type() != QEvent::FileOpen) return false;
        const auto *open = static_cast<QFileOpenEvent *>(event);
        const QString path = open->file();
        if (path.isEmpty()) return false;
        if (handler_) handler_(path);
        else pending_.append(path);
        return true;
    }

private:
    QStringList pending_;
    std::function<void(const QString &)> handler_;
};
