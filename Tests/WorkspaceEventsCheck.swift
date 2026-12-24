// Compiled with WorkspaceEvents.swift by test_workspace_events.py. No AppKit or account.
extension WorkspaceEvents {
    func inject(_ entries: [(String, Int, Int)]) {
        let paths = entries.map { ["path": root + "/" + $0.0, "fileID": $0.2] as NSDictionary }
        let flags = entries.map { FSEventStreamEventFlags($0.1) }
        let ids = entries.indices.map { FSEventStreamEventId(500 + $0) }
        batch(paths as NSArray, paths.count, flags, ids)
    }
}

func check(_ valid: Bool, _ message: String) {
    if !valid {
        FileHandle.standardError.write(Data((message + "\n").utf8))
        exit(1)
    }
}

let path = CommandLine.arguments[1]
var captured: [[String:Any]] = []
let sample = WorkspaceEvents(path) { captured.append($0) }
let create = kFSEventStreamEventFlagItemCreated
let rename = kFSEventStreamEventFlagItemRenamed
sample.inject([(".git/objects/ignored", create, 1), ("../another", create, 2),
               ("node_modules/test", create, 3), ("history", kFSEventStreamEventFlagHistoryDone, 4)])
check(captured.isEmpty, "Leaked an ignored or out-of-scope path")
sample.inject([("sample.txt", create | kFSEventStreamEventFlagItemModified, 42)])
check(captured.last?["items"] as? [[String:String]] ==
      [["path":"sample.txt", "kind":"新增", "writtenID":"42"]], "Missing identity for combined flags")
sample.inject([("temporary", create | rename, 2), ("saved.md", rename, 1), ("saved.md", rename, 2)])
check(captured.last?["items"] as? [[String:String]] == [["path":"saved.md", "kind":"修改"]],
      "Atomic save should contain one change")
for flag in [kFSEventStreamEventFlagMustScanSubDirs, kFSEventStreamEventFlagUserDropped,
             kFSEventStreamEventFlagKernelDropped, kFSEventStreamEventFlagEventIdsWrapped] {
    captured.removeAll()
    sample.inject([("", flag, 0)])
    check(captured.last?["lost"] as? Bool == true && captured.last?["force"] as? Bool == true,
          "Missed event loss")
}
sample.inject((0...325).map { ("file-\($0)", create, $0) })
check(captured.last?["lost"] as? Bool == true &&
      (captured.last?["items"] as? [[String:String]])?.count == 320, "Unbounded file burst")
sample.inject([("root", kFSEventStreamEventFlagRootChanged, 0)])
sample.inject([("outside", create, 1)])
check(captured.last?["ok"] as? Bool == false, "Followed a moved workspace")

func write(_ name: String) {
    try! Data("fixture".utf8).write(to: URL(fileURLWithPath: path + "/" + name))
}

// No sleep or directory checks. Each step starts from the previous native event.
var received = Set<String>(), directories = Set<String>()
var first: WorkspaceEvents!
var second: WorkspaceEvents!
var reopening = false
first = WorkspaceEvents(path) { data in
    let rows = data["items"] as? [[String:String]] ?? []
    received.formUnion(rows.compactMap { $0["path"] })
    if received.contains("授权中.txt") && received.contains("é.md") && !reopening {
        reopening = true
        DispatchQueue.main.async {
            let cursor = first.checkpoint
            first.stop()
            write("重连中.txt")
            second = WorkspaceEvents(path, since: cursor) { packet in
                let items = packet["items"] as? [[String:String]] ?? []
                received.formUnion(items.compactMap { $0["path"] })
                let folders = packet["directories"] as? [[String:String]] ?? []
                directories.formUnion(folders.compactMap { $0["path"] })
                if received.contains("重连中.txt") && directories.isSuperset(of: ["原目录", "新目录"]) {
                    DispatchQueue.main.async {
                        second.stop()
                        exit(0)
                    }
                }
            }
            second.start { ok in
                check(ok, "Could not restart native stream")
                try! FileManager.default.moveItem(atPath: path + "/原目录", toPath: path + "/新目录")
            }
        }
    }
}
write("授权中.txt")
first.start { ok in
    check(ok, "Could not start native stream")
    write("e\u{301}.md")
}
DispatchQueue.main.asyncAfter(deadline: .now() + 10) {
    check(false, "Missing real file deliveries \(received) \(directories)")
}
RunLoop.main.run()
