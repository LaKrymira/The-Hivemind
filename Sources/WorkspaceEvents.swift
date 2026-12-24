import Foundation
import CoreServices
import Darwin

/// The kernel batches project changes. The app neither walks directories nor schedules refreshes.
final class WorkspaceEvents {
    // The system can wait for the user's Documents permission inside
    // FSEventStreamCreate. Keep that wait off AppKit's main queue.
    private final class Stream: @unchecked Sendable {
        private let value: FSEventStreamRef
        init(_ value: FSEventStreamRef) { self.value = value }
        deinit {
            FSEventStreamStop(value)
            FSEventStreamInvalidate(value)
            FSEventStreamRelease(value)
        }
    }
    private var stream: Stream?
    private var cancelled = false
    private var invalidated = false
    // Capture the boundary before creation can block on a Documents prompt.
    // The last delivered ID can be reused only when reopening this exact root.
    private let since: FSEventStreamEventId
    private(set) var checkpoint: FSEventStreamEventId
    let root: String
    let deliver: ([String: Any]) -> Void
    private static let excluded: Set<String> = [
        ".venv","node_modules",".cache","__pycache__","build","dist",".DS_Store",
        "DerivedData",".swiftpm",".build","target",".next",".svn",".hg",".git",
        ".idea",".pytest_cache",".vscode","coverage",".turbo",".aws",".ssh"
    ]
    init(_ path: String, since previous: FSEventStreamEventId? = nil,
         deliver: @escaping ([String: Any]) -> Void) {
        let now = FSEventsGetCurrentEventId()
        let start = previous.flatMap { $0 > 0 && $0 <= now ? $0 : nil } ?? now
        self.since = start == 0 ? FSEventStreamEventId(kFSEventStreamEventIdSinceNow) : start
        self.checkpoint = start
        self.root = path
        self.deliver = deliver
    }

    func start(ready: @escaping (Bool) -> Void) {
        DispatchQueue.global(qos: .userInitiated).async { [self] in
            let prepared = makeStream()
            DispatchQueue.main.async { [self] in
                guard !cancelled else { return }
                if !invalidated { stream = prepared }
                ready(stream != nil)
            }
        }
    }

    private func makeStream() -> Stream? {
        // A stream can be created for a path whose children macOS won't let
        // this process see. Check access off the main queue, without listing it.
        let fd = Darwin.open(root, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
        guard fd >= 0 else { return nil }
        Darwin.close(fd)
        var context = FSEventStreamContext(version: 0,
            info: Unmanaged.passUnretained(self).toOpaque(), retain: nil, release: nil, copyDescription: nil)
        let flags = FSEventStreamCreateFlags(kFSEventStreamCreateFlagUseCFTypes |
                                               kFSEventStreamCreateFlagFileEvents |
                                               kFSEventStreamCreateFlagUseExtendedData |
                                               kFSEventStreamCreateFlagWatchRoot)
        guard let s = FSEventStreamCreate(nil, { _, context, count, eventPaths, eventFlags, ids in
            guard let context else { return }
            let watcher = Unmanaged<WorkspaceEvents>.fromOpaque(context).takeUnretainedValue()
            let array = Unmanaged<NSArray>.fromOpaque(eventPaths).takeUnretainedValue()
            watcher.batch(array, count, eventFlags, ids)
        }, &context, [root] as CFArray, since, 0.22, flags)
        else { return nil }
        FSEventStreamSetDispatchQueue(s, DispatchQueue.main)
        if !FSEventStreamStart(s) {
            FSEventStreamInvalidate(s)
            FSEventStreamRelease(s)
            return nil
        }
        return Stream(s)
    }

    private func batch(_ array: NSArray, _ count: Int, _ flags: UnsafePointer<FSEventStreamEventFlags>,
                       _ ids: UnsafePointer<FSEventStreamEventId>) {
        guard !cancelled, !invalidated else { return }
        var changes: [String: (kind: String, directory: Bool, inode: UInt64?)] = [:]
        var temporary: [UInt64:String] = [:]
        var moved: [UInt64:[String]] = [:]
        var createdAndWritten = Set<String>()
        var paths: [String] = []
        var resync = false
        var lost = array.count != count
        let gap = kFSEventStreamEventFlagMustScanSubDirs | kFSEventStreamEventFlagUserDropped |
                  kFSEventStreamEventFlagKernelDropped | kFSEventStreamEventFlagEventIdsWrapped
        for index in 0..<min(array.count, count) {
            let f = Int(flags[index])
            if f & kFSEventStreamEventFlagRootChanged != 0 {
                // A moved root no longer proves scope. Never follow the move.
                invalidated = true
                deliver(["action":"watching", "root":root, "ok":false])
                return
            }
            if f & gap != 0 { lost = true }
            if f & kFSEventStreamEventFlagEventIdsWrapped != 0 { checkpoint = 0 }
            if f & kFSEventStreamEventFlagHistoryDone != 0 { continue }
            checkpoint = max(checkpoint, ids[index])
            let metadata = array[index] as? NSDictionary
            guard let item = (metadata?["path"] ?? array[index]) as? String,
                  item.hasPrefix(root + "/") else { continue }
            let relative = String(item.dropFirst(root.count+1)).precomposedStringWithCanonicalMapping
            if relative == ".git" || relative.hasPrefix(".git/") {
                if relative == ".git" || relative == ".git/index" || relative == ".git/HEAD" ||
                   relative == ".git/packed-refs" || relative.hasPrefix(".git/refs/heads/") { resync = true }
                continue
            }
            if relative.split(separator: "/", omittingEmptySubsequences: false).contains(where: {
                $0.isEmpty || $0 == ".." || $0 == "." || Self.excluded.contains(String($0))
            }) { continue }
            let directory = f & kFSEventStreamEventFlagItemIsDir != 0
            var kind: String
            if f & kFSEventStreamEventFlagItemRemoved != 0 { kind = "删除" }
            else if f & kFSEventStreamEventFlagItemRenamed != 0 { kind = "更名" }
            else if f & kFSEventStreamEventFlagItemCreated != 0 { kind = "新增" }
            else if !directory && f & kFSEventStreamEventFlagItemModified != 0 { kind = "修改" }
            else { continue }
            if changes[relative] == nil {
                guard paths.count < 320 else { lost = true; continue }
                paths.append(relative)
            }
            // macOS atomic saves can emit a newly created scratch path, the
            // displaced destination, then the scratch inode at that destination.
            // Coalesce only when the IDs prove all three events belong together.
            let fileID = (metadata?["fileID"] as? NSNumber)?.uint64Value
            if !directory && kind == "新增" && f & kFSEventStreamEventFlagItemModified != 0 {
                createdAndWritten.insert(relative)
            }
            if let id = fileID, id != 0, kind == "更名" {
                if directory {
                    if changes[relative]?.inode != id { moved[id, default: []].append(relative) }
                } else if let scratch = temporary[id], scratch != relative,
                          changes[scratch]?.inode == id,
                          let old = changes[relative]?.inode, old != id {
                    changes.removeValue(forKey: scratch)
                    kind = "修改"
                } else if f & kFSEventStreamEventFlagItemCreated != 0 {
                    temporary[id] = relative
                }
            }
            changes[relative] = (kind, directory, fileID)
        }
        if !changes.isEmpty || resync || lost {
            // Keep structural changes out of the agent's file attribution path.
            var rows = [[String:String]](), folders = [[String:String]]()
            for path in paths {
                guard let (kind, directory, inode) = changes[path] else { continue }
                var row = ["path":path, "kind":kind]
                // macOS can repeat Created | Modified for the next save.
                // Send the ID only to the workspace-local metadata reconciler.
                if !directory, kind == "新增", createdAndWritten.contains(path), let id = inode, id > 0 {
                    row["writtenID"] = String(id)
                }
                if directory, let id = inode, let pair = moved[id], pair.count == 2,
                   let other = pair.first(where: { $0 != path }), changes[other]?.inode == id {
                    row["other"] = other
                }
                if directory { folders.append(row) } else { rows.append(row) }
            }
            deliver(["action":"files", "root":root, "items":rows, "directories":folders,
                     "force":resync || lost, "lost":lost])
        }
    }

    func stop() {
        cancelled = true
        stream = nil
    }
}
