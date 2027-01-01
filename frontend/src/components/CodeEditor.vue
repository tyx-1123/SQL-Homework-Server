<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { SchemaTable } from '../types'
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api'
import 'monaco-editor/esm/vs/basic-languages/sql/sql.contribution'
import EditorWorker from 'monaco-editor/esm/vs/editor/editor.worker?worker'

// Monaco 的 SQL 语言支持与 worker 配置
;(self as unknown as { MonacoEnvironment: unknown }).MonacoEnvironment = {
  getWorker: () => new EditorWorker(),
}

const props = withDefaults(defineProps<{ modelValue: string; readonly?: boolean; tables?: SchemaTable[] }>(), { readonly: false })
const emit = defineEmits<{ 'update:modelValue': [string]; run: [] }>()

const host = ref<HTMLDivElement | null>(null)
let completion: monaco.IDisposable | undefined
let editor: monaco.editor.IStandaloneCodeEditor | null = null

onMounted(() => {
  if (!host.value) return
  editor = monaco.editor.create(host.value, {
    value: props.modelValue,
    language: 'sql',
    theme: 'vs',
    automaticLayout: true,
    minimap: { enabled: false },
    fontSize: 13,
    lineHeight: 21,
    tabSize: 2,
    scrollBeyondLastLine: false,
    readOnly: props.readonly,
    padding: { top: 10, bottom: 10 },
    renderLineHighlight: 'line',
    scrollbar: { verticalScrollbarSize: 8, horizontalScrollbarSize: 8 },
  })

  completion = monaco.languages.registerCompletionItemProvider('sql', {
    triggerCharacters: ['.'],
    provideCompletionItems(model, position) {
      if (model !== editor?.getModel()) return { suggestions: [] }
      const word = model.getWordUntilPosition(position)
      const range = new monaco.Range(position.lineNumber, word.startColumn, position.lineNumber, word.endColumn)
      const keywords = 'SELECT FROM WHERE ORDER BY GROUP HAVING JOIN LEFT INNER ON AS LIMIT CREATE TABLE INSERT INTO VALUES UPDATE SET DISTINCT COUNT SUM AVG MAX MIN DESC ASC AND OR'.split(' ')
      const items = new Map(keywords.map(key => [key, monaco.languages.CompletionItemKind.Keyword]))
      for (const table of props.tables ?? []) {
        items.set(table.name, monaco.languages.CompletionItemKind.Struct)
        for (const column of table.columns) items.set(column.name, monaco.languages.CompletionItemKind.Field)
      }
      return { suggestions: Array.from(items, ([label, kind]) => ({ label, kind, insertText: label, range })) }
    },
  })

  editor.onDidChangeModelContent(() => {
    const value = editor?.getValue() ?? ''
    if (value !== props.modelValue) emit('update:modelValue', value)
  })

  editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter, () => emit('run'))
})

watch(
  () => props.modelValue,
  (value) => {
    if (editor && value !== editor.getValue()) editor.setValue(value)
  },
)

watch(
  () => props.readonly,
  (value) => editor?.updateOptions({ readOnly: value }),
)

onBeforeUnmount(() => {
  completion?.dispose()
  const model = editor?.getModel()
  editor?.dispose()
  model?.dispose()
  editor = null
})

defineExpose({
  focus() {
    editor?.focus()
  },
  async formatSql() {
    const { format } = await import('sql-formatter')
    const model = editor?.getModel()
    if (!editor || !model) return
    const text = format(model.getValue(), { language: 'mysql', tabWidth: 2, keywordCase: 'upper' })
    editor.pushUndoStop()
    editor.executeEdits('formatter', [{range: model.getFullModelRange(), text}])
    editor.pushUndoStop()
  },
  selectedLine() {
    return editor?.getSelection()?.startLineNumber ?? 1
  },
  showError(line: number) {
    editor?.revealLineInCenter(line)
    editor?.setPosition({ lineNumber: line, column: 1 })
    editor?.focus()
  },
  getSelection(): string {
    const model = editor?.getModel()
    const selection = editor?.getSelection()
    if (!model || !selection) return ''
    return model.getValueInRange(selection)
  },
})
</script>

<template>
  <div ref="host" class="editor-host"></div>
</template>
