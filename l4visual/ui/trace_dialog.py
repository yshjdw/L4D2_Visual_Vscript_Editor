"""Shared TraceLine configuration for statement and nestable ray blocks."""
from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QLineEdit,
                               QComboBox, QCheckBox, QGridLayout, QLabel, QDialogButtonBox)
from ..display_profile import current_profile
from ..quick_literals import LITERAL_GROUPS
from ..codegen import expression


from ..trace_config import TRACE_FLAGS, mask_bits, signed_mask, TRACE_DEFAULTS, current_trace_values, update_trace_values

class TraceLineConfigDialog(QDialog):
    def __init__(self, block, parent=None):
        super().__init__(parent, Qt.Dialog)
        self.block = block
        self.english = current_profile().language == 'en'
        self.setWindowTitle('TraceLine configuration' if self.english else 'TraceLine 配置工作区')
        self.resize(625, 340)
        main = QVBoxLayout(self)
        help_text = ('Set the trace parameters. TraceLine writes hit/pos/enthit/fraction etc. '
                     'into the result table. The ray expression returns a table or null.'
                     if self.english else
                     '设置射线参数。TraceLine 将 hit/pos/enthit/fraction 等结果写入 Table；射线表达式返回 Table 或 null。')
        header = QLabel(help_text)
        header.setWordWrap(True)
        main.addWidget(header)
        form = QFormLayout()
        main.addLayout(form)
        self.old_values = current_trace_values(block)
        texts = [expression(value) for value in self.old_values]
        names = (('Start position (Vector)', 'End position (Vector)', 'Ignored entity', 'Collision mask (integer)')
                 if self.english else
                 ('起点（Vector）', '终点（Vector）', '忽略的实体', '碰撞掩码（整数）'))
        hints = (('Ray starting point; e.g. player.EyePosition()',
                  'Ray destination, not direction; e.g. start + forward * 1000',
                  'Entity ignored for collision, or null',
                  'Select a mask preset or enter a Squirrel integer expression')
                 if self.english else
                 ('射线起点，例如 player.EyePosition()',
                  '射线终点（不是方向），例如 start + forward * 1000',
                  '忽略碰撞的实体，也可填 null',
                  '选择掩码预设，或者输入 Squirrel 整数表达式'))
        self.fields = []
        for i in range(3):
            field = QLineEdit(texts[i])
            field.setToolTip(hints[i])
            form.addRow(names[i], field)
            self.fields.append(field)
        self.preset = QComboBox()
        self.preset.addItem('Custom / expression' if self.english else '自定义 / 表达式')
        for value, zh, en in LITERAL_GROUPS['trace_mask']['entries']:
            self.preset.addItem(f'{en if self.english else zh}  ·  {value}', value)
        form.addRow('Mask preset' if self.english else '掩码预设', self.preset)
        mask = QLineEdit(texts[3])
        mask.setToolTip(hints[3])
        form.addRow(names[3], mask)
        self.fields.append(mask)
        grid = QGridLayout()
        main.addLayout(grid)
        self.flags = {}
        for index, (bit, zh, en) in enumerate(TRACE_FLAGS):
            box = QCheckBox(en if self.english else zh)
            box.setToolTip(f'0x{bit:08X}  ·  {bit}')
            self.flags[bit] = box
            grid.addWidget(box, index // 4, index % 4)
            box.clicked.connect(lambda checked, b=bit: self.toggle_bit(b, checked))
        self.mask_info = QLabel()
        self.mask_info.setWordWrap(True)
        main.addWidget(self.mask_info)
        self.preset.currentIndexChanged.connect(self.select_preset)
        mask.textChanged.connect(self.sync_mask)
        self.sync_mask(mask.text())
        self.output = None
        if block.kind == 'trace_line':
            self.output = QLineEdit(str(block.args.get('output', 'trace')))
            self.output.setToolTip('Name of the result table variable; blank discards the result.' if self.english
                                   else '保存追踪结果的 Table 变量名；留空则不保存结果。')
            form.addRow('Output variable' if self.english else '结果变量名', self.output)
        note = QLabel(('Existing nested input blocks stay intact unless you change their value here. '
                       'Use the canvas sockets to drag expressions into parameters.' if self.english else
                       '原有嵌套参数在未修改时保持不变；需要拖入表达式积木请使用画布上的参数槽。'))
        note.setWordWrap(True)
        main.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        main.addWidget(buttons)

    def select_preset(self, index):
        if index > 0:
            self.fields[3].setText(self.preset.itemData(index))
        else:
            self.fields[3].setFocus()
            self.fields[3].selectAll()

    def toggle_bit(self, bit, checked):
        bits = mask_bits(self.fields[3].text())
        if bits is not None:
            self.fields[3].setText(signed_mask(bits | bit if checked else bits & ~bit))

    def sync_mask(self, text):
        bits = mask_bits(text)
        index = self.preset.findData(signed_mask(bits)) if bits is not None else 0
        with QSignalBlocker(self.preset):
            self.preset.setCurrentIndex(max(0, index))
        for bit, box in self.flags.items():
            box.setEnabled(bits is not None)
            box.setChecked(bits is not None and bool(bits & bit))
        if bits is None:
            info = ('Expression preserved. Choose a preset or enter an integer to edit flags.'
                    if self.english else '保留原表达式。选择预设或输入整数后可勾选碰撞类别。')
        else:
            other = bits & ~sum(self.flags)
            info = f'{signed_mask(bits)}  ·  0x{bits:08X}'
            if other:
                info += ('  ·  Other bits retained' if self.english else '  ·  保留其他位') + f' 0x{other:08X}'
        self.mask_info.setText(info)

    def accept(self):
        values = []
        for i, field in enumerate(self.fields):
            entered = field.text().strip()
            if not entered:
                entered = TRACE_DEFAULTS[i]
            old_code = expression(self.old_values[i])
            values.append(self.old_values[i] if entered == old_code else entered)
        update_trace_values(self.block, values)
        if self.output is not None:
            self.block.args['output'] = self.output.text().strip()
        super().accept()
