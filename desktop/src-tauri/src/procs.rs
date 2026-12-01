//! Process-tree control for the server and everything it starts (reading sidecars, Node readers, …).
//!
//! * POSIX: the server starts in its own process group. Sidecars that start their own session leave that group, so
//!   the shell also snapshots the server's descendants (procfs on Linux, `ps` on macOS) while the server is alive and
//!   kills that snapshot plus the group at the end.
//! * Windows: the server is assigned to a Job Object with KILL_ON_JOB_CLOSE right after it starts; its children
//!   (and their nested jobs) are in that job, and terminating or closing the job ends the whole tree — also when the
//!   shell itself crashes.

use std::collections::{BTreeSet, HashMap};
use std::process::{Child, Command};

/// Configure `command` so its tree can be stopped as a unit.
pub fn prepare(command: &mut Command) {
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW);
    }
}

/// Parse `pid ppid` pairs (the `ps -A -o pid= -o ppid=` format).
pub fn parse_ps_pairs(text: &str) -> HashMap<u32, u32> {
    text.lines()
        .filter_map(|line| {
            let mut it = line.split_whitespace();
            Some((it.next()?.parse().ok()?, it.next()?.parse().ok()?))
        })
        .collect()
}

/// Parse the parent pid out of `/proc/<pid>/stat` (field 4; the command name in field 2 may contain spaces).
pub fn parse_proc_stat_ppid(stat: &str) -> Option<u32> {
    let after = &stat[stat.rfind(')')? + 1..];
    after.split_whitespace().nth(1)?.parse().ok()
}

/// All descendants of `root` given a pid → parent map.
pub fn descendants_in(parents: &HashMap<u32, u32>, root: u32) -> BTreeSet<u32> {
    let mut children: HashMap<u32, Vec<u32>> = HashMap::new();
    for (&pid, &ppid) in parents {
        if pid != ppid {
            children.entry(ppid).or_default().push(pid);
        }
    }
    let mut out = BTreeSet::new();
    let mut stack = vec![root];
    while let Some(pid) = stack.pop() {
        for &child in children.get(&pid).map(Vec::as_slice).unwrap_or(&[]) {
            if out.insert(child) {
                stack.push(child);
            }
        }
    }
    out
}

/// The current pid → parent map (POSIX). Empty when it cannot be read.
pub fn process_parents() -> HashMap<u32, u32> {
    #[cfg(target_os = "linux")]
    {
        let mut map = HashMap::new();
        if let Ok(entries) = std::fs::read_dir("/proc") {
            for entry in entries.flatten() {
                let Some(pid) = entry.file_name().to_str().and_then(|n| n.parse::<u32>().ok()) else { continue };
                if let Some(ppid) = std::fs::read_to_string(entry.path().join("stat")).ok().as_deref().and_then(parse_proc_stat_ppid) {
                    map.insert(pid, ppid);
                }
            }
        }
        map
    }
    #[cfg(all(unix, not(target_os = "linux")))]
    {
        Command::new("ps")
            .args(["-A", "-o", "pid=", "-o", "ppid="])
            .output()
            .map(|o| parse_ps_pairs(&String::from_utf8_lossy(&o.stdout)))
            .unwrap_or_default()
    }
    #[cfg(windows)]
    {
        HashMap::new() // the Job Object tracks the tree on Windows
    }
}

pub fn descendants(root: u32) -> BTreeSet<u32> {
    descendants_in(&process_parents(), root)
}

/// Is `pid` a live (non-zombie) process?
pub fn alive(pid: u32) -> bool {
    #[cfg(target_os = "linux")]
    {
        match std::fs::read_to_string(format!("/proc/{pid}/stat")) {
            Ok(stat) => {
                let state = stat.rfind(')').and_then(|i| stat[i + 1..].split_whitespace().next().map(str::to_owned));
                !matches!(state.as_deref(), Some("Z") | Some("X"))
            }
            Err(_) => false,
        }
    }
    #[cfg(all(unix, not(target_os = "linux")))]
    {
        // SAFETY: kill with signal 0 only checks that the process exists.
        unsafe { libc::kill(pid as libc::pid_t, 0) == 0 }
    }
    #[cfg(windows)]
    {
        windows_impl::alive(pid)
    }
}

/// The tree handle for one started server.
pub struct Tree {
    root: u32,
    /// POSIX: descendants seen while the server ran (sidecars may have left the process group).
    seen: BTreeSet<u32>,
    #[cfg(windows)]
    job: Option<windows_impl::Job>,
}

impl Tree {
    /// Call right after spawning. On Windows this assigns the child to a new kill-on-close Job Object.
    pub fn adopt(child: &Child) -> Tree {
        Tree {
            root: child.id(),
            seen: BTreeSet::new(),
            #[cfg(windows)]
            job: windows_impl::Job::for_child(child).ok(),
        }
    }

    pub fn root(&self) -> u32 {
        self.root
    }

    /// Remember the server's current descendants (POSIX). Cheap; called before a stop and periodically.
    pub fn snapshot(&mut self) {
        #[cfg(unix)]
        self.seen.extend(descendants(self.root));
    }

    pub fn known_descendants(&self) -> &BTreeSet<u32> {
        &self.seen
    }

    /// Ask the server to stop through the OS (SIGTERM to the process group). Windows has no equivalent for a
    /// windowless child: the stdin pipe is the graceful path there.
    pub fn terminate(&self) {
        #[cfg(unix)]
        // SAFETY: plain signal delivery to the group we created.
        unsafe {
            libc::kill(-(self.root as libc::pid_t), libc::SIGTERM);
        }
    }

    /// Kill everything: the group, every descendant seen, and (Windows) the whole job.
    pub fn kill_all(&mut self) {
        #[cfg(unix)]
        {
            self.snapshot();
            // SAFETY: SIGKILL to our own process group and to processes we saw descend from our server.
            unsafe {
                libc::kill(-(self.root as libc::pid_t), libc::SIGKILL);
                for &pid in &self.seen {
                    if alive(pid) {
                        libc::kill(pid as libc::pid_t, libc::SIGKILL);
                    }
                }
            }
        }
        #[cfg(windows)]
        if let Some(job) = &self.job {
            job.terminate();
        }
    }
}

#[cfg(windows)]
mod windows_impl {
    use std::os::windows::io::AsRawHandle;
    use std::process::Child;
    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE, STILL_ACTIVE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation, SetInformationJobObject,
        TerminateJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_BREAKAWAY_OK,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };
    use windows_sys::Win32::System::Threading::{GetExitCodeProcess, OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION};

    pub struct Job(HANDLE);

    // SAFETY: a job handle may be used from any thread.
    unsafe impl Send for Job {}
    unsafe impl Sync for Job {}

    impl Job {
        pub fn for_child(child: &Child) -> std::io::Result<Job> {
            // SAFETY: plain Win32 calls on handles we own; the struct is zero-initialised as the API expects.
            unsafe {
                let job = CreateJobObjectW(std::ptr::null(), std::ptr::null());
                if job.is_null() {
                    return Err(std::io::Error::last_os_error());
                }
                let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
                // Kill the tree when the last handle closes (the shell exits or crashes). BREAKAWAY_OK keeps the
                // backend free to put its own sidecars in their own jobs, as it does on Windows.
                info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_BREAKAWAY_OK;
                let ok = SetInformationJobObject(
                    job,
                    JobObjectExtendedLimitInformation,
                    &info as *const _ as *const _,
                    std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
                );
                if ok == 0 || AssignProcessToJobObject(job, child.as_raw_handle() as HANDLE) == 0 {
                    let error = std::io::Error::last_os_error();
                    CloseHandle(job);
                    return Err(error);
                }
                Ok(Job(job))
            }
        }

        pub fn terminate(&self) {
            // SAFETY: valid job handle owned by self.
            unsafe {
                TerminateJobObject(self.0, 1);
            }
        }
    }

    impl Drop for Job {
        fn drop(&mut self) {
            // SAFETY: closing our own handle; KILL_ON_JOB_CLOSE ends anything left.
            unsafe {
                CloseHandle(self.0);
            }
        }
    }

    pub fn alive(pid: u32) -> bool {
        // SAFETY: query-only handle, closed before returning.
        unsafe {
            let h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
            if h.is_null() {
                return false;
            }
            let mut code = 0u32;
            let ok = GetExitCodeProcess(h, &mut code);
            CloseHandle(h);
            ok != 0 && code == STILL_ACTIVE as u32
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn descendants_follow_the_whole_tree() {
        let parents = parse_ps_pairs("  1     0\n 10 1\n 11 10\n 12 11\n 13 10\n 20 1\nnot a line\n");
        assert_eq!(descendants_in(&parents, 10), BTreeSet::from([11, 12, 13]));
        assert!(descendants_in(&parents, 12).is_empty());
    }

    #[test]
    fn proc_stat_ppid_handles_spaces_in_the_name() {
        assert_eq!(parse_proc_stat_ppid("4242 (python3 -m x) S 4100 4242 4242 0 -1"), Some(4100));
        assert_eq!(parse_proc_stat_ppid("garbage"), None);
    }

    #[cfg(unix)]
    #[test]
    fn kill_all_ends_a_child_and_its_grandchild() {
        let mut cmd = Command::new("sh");
        cmd.args(["-c", "sleep 300 & sleep 300"]);
        prepare(&mut cmd);
        let mut child = cmd.spawn().unwrap();
        let mut tree = Tree::adopt(&child);
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(5);
        while tree.known_descendants().is_empty() && std::time::Instant::now() < deadline {
            tree.snapshot();
            std::thread::sleep(std::time::Duration::from_millis(20));
        }
        let seen: Vec<u32> = tree.known_descendants().iter().copied().collect();
        assert!(!seen.is_empty(), "grandchild visible");
        tree.kill_all();
        child.wait().unwrap();
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(5);
        while seen.iter().any(|&p| alive(p)) && std::time::Instant::now() < deadline {
            std::thread::sleep(std::time::Duration::from_millis(20));
        }
        assert!(seen.iter().all(|&p| !alive(p)), "no orphans: {seen:?}");
    }
}
