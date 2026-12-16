"""Choose a new, editable project without writing any files."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QListWidget, QVBoxLayout,
)

from ..display_profile import current_profile
from ..examples import builtin_examples
from ..models import Project


def choose_example(parent) -> Project | None:
    language = current_profile().language
    zh = language == 'zh'
    examples = builtin_examples(language)
    dialog = QDialog(parent)
    dialog.setWindowTitle('打开内置示例' if zh else 'Open built-in example')
    dialog.resize(700, 345)
    root = QVBoxLayout(dialog)
    root.addWidget(QLabel('选择示例以创建可编辑的副本。' if zh else
                          'Choose an example to open an editable copy.'))
    content = QHBoxLayout()
    root.addLayout(content, 1)
    listing = QListWidget()
    listing.setObjectName('builtinExampleList')
    listing.addItems([item.project.name for item in examples])
    listing.setSpacing(5)
    listing.setMinimumWidth(listing.sizeHintForColumn(0) + 34)
    content.addWidget(listing, 1)
    details = QFormLayout()
    details.setContentsMargins(12, 8, 6, 6)
    details.setVerticalSpacing(14)
    content.addLayout(details, 2)
    fields = {}
    for key, en, cn in [('purpose', 'Purpose', '用途'), ('blocks', 'Blocks', '使用的积木'),
                        ('trigger', 'In game', '游戏内触发'), ('expected', 'Expected', '预期结果')]:
        label = QLabel()
        label.setWordWrap(True)
        label.setTextFormat(Qt.PlainText)
        details.addRow(cn if zh else en, label)
        fields[key] = label
    buttons = QDialogButtonBox(QDialogButtonBox.Open | QDialogButtonBox.Cancel)
    open_button = buttons.button(QDialogButtonBox.Open)
    open_button.setText('打开副本' if zh else 'Open copy')
    buttons.button(QDialogButtonBox.Cancel).setText('取消' if zh else 'Cancel')
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    root.addWidget(buttons)

    def describe(row):
        open_button.setEnabled(row >= 0)
        for key, label in fields.items():
            label.setText(getattr(examples[row], key) if row >= 0 else '')

    listing.currentRowChanged.connect(describe)
    listing.itemDoubleClicked.connect(dialog.accept)
    listing.setCurrentRow(0)
    try:
        if dialog.exec() and listing.currentRow() >= 0:
            return examples[listing.currentRow()].project
        return None
    finally:
        dialog.deleteLater()
