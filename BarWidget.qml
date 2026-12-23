import QtQuick
import QtQuick.Layouts
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "marcupsher.hypridle"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  property bool popupOpen: false
  property bool configLoaded: false
  property bool pluginEnabled: true
  property int timeoutSeconds: 300
  property string activeId: ""
  property bool skipWhenLocked: true
  property bool respectStayAwake: true
  property bool allowSdlScreensaver: true
  property var entries: []
  property bool hypridleInstalled: true
  property bool hypridleRunning: false
  property bool addingEntry: false
  property string editingId: ""
  property string formError: ""
  property bool busy: false

  readonly property string helperPath: Qt.resolvedUrl("hypridle-ctl.py").toString().replace(/^file:\/\//, "")
  readonly property var timeoutPresets: [
    { label: "1m", seconds: 60 },
    { label: "2m", seconds: 120 },
    { label: "5m", seconds: 300 },
    { label: "10m", seconds: 600 },
    { label: "15m", seconds: 900 },
    { label: "30m", seconds: 1800 }
  ]

  function close() {
    popupOpen = false
    if (browseProc.running) return
    addingEntry = false
    editingId = ""
    formError = ""
  }

  function splitCommand(cmd) {
    var trimmed = String(cmd || "").trim()
    if (!trimmed) return { executable: "", flags: "" }
    var ch = trimmed.charAt(0)
    if (ch === "'" || ch === "\"") {
      var end = trimmed.indexOf(ch, 1)
      if (end !== -1) {
        return {
          executable: trimmed.slice(0, end + 1),
          flags: trimmed.slice(end + 1).trim()
        }
      }
    }
    var spaceIdx = trimmed.search(/\s/)
    if (spaceIdx === -1) return { executable: trimmed, flags: "" }
    return {
      executable: trimmed.slice(0, spaceIdx),
      flags: trimmed.slice(spaceIdx + 1).trim()
    }
  }

  function startEdit(entry) {
    var parts = splitCommand(entry.command)
    editingId = String(entry.id || "")
    nameField.text = String(entry.name || "")
    executableField.text = parts.executable
    flagsField.text = parts.flags
    processField.text = String(entry.processName || "")
    formError = ""
    addingEntry = true
    Qt.callLater(function() { nameField.forceActiveFocus() })
  }

  function activeEntry() {
    for (var i = 0; i < entries.length; i++) {
      if (entries[i].id === activeId) return entries[i]
    }
    return null
  }

  function formatTimeout(secs) {
    if (secs >= 60 && secs % 60 === 0) return (secs / 60) + "m"
    return secs + "s"
  }

  function plainSafe(value) {
    return String(value || "").replace(/</g, "\u2039").replace(/>/g, "\u203A")
  }

  function tooltipLabel() {
    if (!pluginEnabled) return strings.t("tooltip.disabled")
    var entry = activeEntry()
    if (!entry) return strings.t("tooltip.noSelection")
    return strings.t("tooltip.active").arg(plainSafe(entry.name)).arg(formatTimeout(timeoutSeconds))
  }

  function statusLabel() {
    if (!hypridleInstalled) return strings.t("status.notInstalled")
    return hypridleRunning ? strings.t("status.running") : strings.t("status.stopped")
  }

  function applyStatusResponse(rawText) {
    var trimmed = String(rawText || "").trim()
    if (!trimmed) return
    try {
      var data = JSON.parse(trimmed)
      if (data.config) {
        pluginEnabled = Boolean(data.config.enabled)
        timeoutSeconds = Number(data.config.timeout) || 300
        activeId = String(data.config.activeId || "")
        skipWhenLocked = data.config.skipWhenLocked !== false
        respectStayAwake = data.config.respectStayAwake !== false
        allowSdlScreensaver = data.config.allowSdlScreensaver !== false
        entries = Array.isArray(data.config.entries) ? data.config.entries : []
      }
      if (data.hypridleInstalled !== undefined) hypridleInstalled = Boolean(data.hypridleInstalled)
      if (data.hypridleRunning !== undefined) hypridleRunning = Boolean(data.hypridleRunning)
      configLoaded = true
      formError = ""
    } catch (e) {
      formError = strings.t("error.generic")
    }
  }

  function currentConfigPayload(overrides) {
    var cfg = {
      enabled: pluginEnabled,
      timeout: timeoutSeconds,
      activeId: activeId,
      skipWhenLocked: skipWhenLocked,
      respectStayAwake: respectStayAwake,
      allowSdlScreensaver: allowSdlScreensaver,
      entries: entries
    }
    if (overrides) {
      for (var k in overrides) cfg[k] = overrides[k]
    }
    return cfg
  }

  function refreshStatus() {
    if (statusProc.running) return
    statusProc.command = ["python3", helperPath, "status"]
    statusProc.running = true
  }

  function saveConfig(overrides) {
    if (applyProc.running) return
    busy = true
    var payload = JSON.stringify(currentConfigPayload(overrides))
    applyProc.command = ["python3", helperPath, "apply", "--json", payload]
    applyProc.running = true
  }

  function previewEntry(entryId) {
    if (previewProc.running) return
    var targetId = entryId || activeId
    if (!targetId) return
    root.close()
    previewProc.command = ["python3", helperPath, "preview", "--id", targetId]
    previewProc.running = true
  }

  function browseExecutable() {
    if (browseProc.running) return
    formError = ""
    browseProc.command = ["python3", helperPath, "browse"]
    browseProc.running = true
  }

  function restartDaemon() {
    if (restartProc.running) return
    busy = true
    restartProc.command = ["python3", helperPath, "restart"]
    restartProc.running = true
  }

  function saveEntryFromForm() {
    var name = String(nameField.text || "").trim()
    var exe = String(executableField.text || "").trim()
    var flags = String(flagsField.text || "").trim()
    var procName = String(processField.text || "").trim()
    if (!name || !exe) {
      formError = strings.t("error.required")
      return
    }
    var fullCmd = flags ? (exe + " " + flags) : exe
    var nextEntries = entries.slice()
    var nextActive = activeId

    if (editingId) {
      for (var j = 0; j < nextEntries.length; j++) {
        if (nextEntries[j].id === editingId) {
          nextEntries[j] = {
            id: editingId,
            name: name,
            command: fullCmd,
            processName: procName
          }
          break
        }
      }
      nextActive = editingId
    } else {
      var existingIds = {}
      for (var i = 0; i < entries.length; i++) {
        existingIds[entries[i].id] = true
      }
      var baseId = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "screensaver"
      var newId = baseId
      var counter = 2
      while (existingIds[newId]) {
        newId = baseId + "-" + counter
        counter++
      }
      nextEntries.push({
        id: newId,
        name: name,
        command: fullCmd,
        processName: procName
      })
      nextActive = newId
    }

    nameField.text = ""
    executableField.text = ""
    flagsField.text = ""
    processField.text = ""
    editingId = ""
    addingEntry = false
    formError = ""
    saveConfig({ entries: nextEntries, activeId: nextActive })
  }

  function removeEntry(entryId) {
    var nextEntries = []
    for (var i = 0; i < entries.length; i++) {
      if (entries[i].id !== entryId) nextEntries.push(entries[i])
    }
    var nextActive = activeId === entryId ? (nextEntries.length > 0 ? nextEntries[0].id : "") : activeId
    saveConfig({ entries: nextEntries, activeId: nextActive })
  }

  Component.onCompleted: refreshStatus()

  Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  Process {
    id: statusProc
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: root.applyStatusResponse(text)
    }
  }

  Process {
    id: applyProc
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: root.applyStatusResponse(text)
    }
    onExited: function(exitCode) {
      root.busy = false
      if (exitCode !== 0) root.formError = strings.t("error.generic")
    }
  }

  Process {
    id: previewProc
  }

  Process {
    id: browseProc
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        var trimmed = String(text || "").trim()
        if (trimmed) {
          try {
            var data = JSON.parse(trimmed)
            if (data.error) {
              root.formError = strings.t("error.noFilePicker")
            } else if (data.command) {
              executableField.text = String(data.command)
              if (!String(nameField.text || "").trim() && data.suggestedName) {
                nameField.text = String(data.suggestedName)
              }
            }
          } catch (e) {
            root.formError = strings.t("error.generic")
          }
        }
        root.addingEntry = true
        root.popupOpen = true
      }
    }
  }

  Process {
    id: restartProc
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: root.applyStatusResponse(text)
    }
    onExited: root.busy = false
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: "\u{F04B2}"
    active: false
    tooltipText: root.tooltipLabel()
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) {
        root.previewEntry(root.activeId)
      } else {
        root.popupOpen = !root.popupOpen
        if (root.popupOpen) root.refreshStatus()
      }
    }
  }

  KeyboardPanel {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    yielding: browseProc.running
    focusTarget: root.addingEntry ? nameField : null
    contentWidth: popup.fittedContentWidth(Style.space(340))
    contentHeight: popup.fittedContentHeight(column.implicitHeight)

    Column {
      id: column
      width: parent.width
      spacing: Style.space(10)
      Keys.onEscapePressed: root.close()

      RowLayout {
        width: parent.width
        spacing: Style.space(8)

        Text {
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: strings.t("title")
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.subtitle
          font.bold: true
        }

        Text {
          textFormat: Text.PlainText
          text: root.statusLabel()
          color: root.hypridleRunning ? Commons.Color.accent : Qt.darker(Commons.Color.popups.text, 1.4)
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }
      }

      Text {
        visible: !root.hypridleInstalled
        width: parent.width
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        text: strings.t("hint.notInstalled")
        color: Qt.darker(Commons.Color.popups.text, 1.3)
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
      }

      PanelSeparator {
        width: parent.width
      }

      RowLayout {
        width: parent.width
        spacing: Style.space(8)

        PanelSectionHeader {
          Layout.fillWidth: true
          text: strings.t("section.screensaver")
          foreground: Commons.Color.popups.text
        }

        ToggleSwitch {
          checked: root.pluginEnabled
          busy: root.busy
          trackHeight: 20
          onToggled: root.saveConfig({ enabled: !root.pluginEnabled })
        }
      }

      Text {
        visible: root.entries.length === 0 && !root.addingEntry
        opacity: root.pluginEnabled ? 1 : 0.45
        textFormat: Text.PlainText
        text: strings.t("empty")
        color: Qt.darker(Commons.Color.popups.text, 1.5)
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
      }

      Column {
        width: parent.width
        spacing: Style.space(4)
        opacity: root.pluginEnabled ? 1 : 0.45

        Repeater {
          model: root.entries

          RowLayout {
            required property var modelData
            width: parent.width
            spacing: Style.space(4)

            Button {
              Layout.fillWidth: true
              text: root.plainSafe(modelData.name)
              tooltipText: root.plainSafe(modelData.command)
              selected: modelData.id === root.activeId
              leftAlign: true
              onClicked: root.saveConfig({ activeId: modelData.id })
            }

            Button {
              text: "\u270E"
              tooltipText: strings.t("action.edit")
              horizontalPadding: Style.space(6)
              onClicked: root.startEdit(modelData)
            }

            Button {
              text: "\u00D7"
              tooltipText: strings.t("action.remove")
              horizontalPadding: Style.space(8)
              onClicked: root.removeEntry(modelData.id)
            }
          }
        }
      }

      Button {
        visible: !root.addingEntry
        width: parent.width
        text: strings.t("action.add")
        bordered: true
        onClicked: {
          root.editingId = ""
          nameField.text = ""
          executableField.text = ""
          flagsField.text = ""
          processField.text = ""
          root.formError = ""
          root.addingEntry = true
          Qt.callLater(function() { nameField.forceActiveFocus() })
        }
      }

      Column {
        visible: root.addingEntry
        width: parent.width
        spacing: Style.space(6)

        TextField {
          id: nameField
          width: parent.width
          placeholderText: strings.t("form.namePlaceholder")
          foreground: Commons.Color.popups.text
        }

        RowLayout {
          width: parent.width
          spacing: Style.space(6)

          TextField {
            id: executableField
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.preferredWidth: 0
            placeholderText: strings.t("form.executablePlaceholder")
            foreground: Commons.Color.popups.text
          }

          Button {
            Layout.fillWidth: false
            horizontalPadding: Style.space(8)
            text: strings.t("action.browse")
            bordered: true
            onClicked: root.browseExecutable()
          }
        }

        TextField {
          id: flagsField
          width: parent.width
          placeholderText: strings.t("form.flagsPlaceholder")
          foreground: Commons.Color.popups.text
        }

        TextField {
          id: processField
          width: parent.width
          placeholderText: strings.t("form.processNamePlaceholder")
          foreground: Commons.Color.popups.text
        }

        RowLayout {
          width: parent.width
          spacing: Style.space(6)

          Button {
            Layout.fillWidth: true
            text: strings.t("action.save")
            selected: true
            onClicked: root.saveEntryFromForm()
          }

          Button {
            Layout.fillWidth: true
            text: strings.t("action.cancel")
            bordered: true
            onClicked: {
              root.addingEntry = false
              root.editingId = ""
              root.formError = ""
            }
          }
        }
      }

      Text {
        visible: root.formError.length > 0
        width: parent.width
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        text: root.formError
        color: Commons.Color.accent
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
      }

      PanelSeparator {
        width: parent.width
      }

      PanelSectionHeader {
        text: strings.t("section.timeout")
        foreground: Commons.Color.popups.text
      }

      RowLayout {
        width: parent.width
        spacing: Style.space(4)
        opacity: root.pluginEnabled ? 1 : 0.45

        Repeater {
          model: root.timeoutPresets

          Button {
            required property var modelData
            Layout.fillWidth: true
            text: modelData.label
            selected: root.timeoutSeconds === modelData.seconds
            horizontalPadding: Style.space(4)
            onClicked: root.saveConfig({ timeout: modelData.seconds })
          }
        }
      }

      PanelSeparator {
        width: parent.width
      }

      RowLayout {
        width: parent.width
        spacing: Style.space(6)

        Button {
          Layout.fillWidth: true
          text: strings.t("action.preview")
          bordered: true
          opacity: root.activeId.length > 0 ? 1 : 0.45
          onClicked: root.previewEntry(root.activeId)
        }

        Button {
          Layout.fillWidth: true
          text: strings.t("action.restart")
          bordered: true
          onClicked: root.restartDaemon()
        }
      }
    }
  }
}
