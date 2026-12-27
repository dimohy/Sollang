"""Starts programs in WSL: any executable, and Python scripts that use aioquic without importing it anew each time.

One process with all modules forks a child for each program. It reads one JSON list per line:
[number, "start", program, folder, arguments] or [number, "kill"], and writes [number, "out" or "err", text]
as the child writes, and [number, "exit", [code, octets]] at its end with its peak memory. Its first line says
that it is ready. At the end of its input all children end.
"""
import json, os, random, runpy, selectors, signal, sys, traceback
import aioquic.asyncio.client, aioquic.asyncio.server, aioquic.h3.connection  # What the programs import.


def run(program, folder, arguments):
    """The child: becomes the program, or runs a script as if it had been started on its own and returns the exit code."""
    try:
        os.chdir(folder)
        if not program.endswith(".py"):
            os.execv(program, [program, *arguments])
        random.seed()
        sys.argv = [program, *arguments]
        sys.path[0] = os.path.dirname(program)
        runpy.run_path(program, run_name="__main__")
    except SystemExit as end:
        return end.code if isinstance(end.code, int) else int(end.code is not None)
    except BaseException:
        traceback.print_exc()
        return 1
    return 0


class Forker:
    def __init__(self):
        self.selector, self.children = selectors.DefaultSelector(), {}
        self.selector.register(0, selectors.EVENT_READ, None)

    def tell(self, *values):
        data = json.dumps(values).encode() + b"\n"
        while data:
            data = data[os.write(1, data):]

    def start(self, number, program, folder, arguments):
        pipes = {"out": os.pipe(), "err": os.pipe()}
        child = os.fork()
        if child == 0:
            os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
            os.dup2(pipes["out"][1], 1)
            os.dup2(pipes["err"][1], 2)
            os.closerange(3, 1024)
            code = run(program, folder, arguments)
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(code)
        self.children[number] = [child, len(pipes)]
        for name, (read, write) in pipes.items():
            os.close(write)
            self.selector.register(read, selectors.EVENT_READ, (number, name))

    def read(self, pipe, number, name):
        data = os.read(pipe, 65536)
        if data:
            self.tell(number, name, data.decode(errors="replace"))
            return
        self.selector.unregister(pipe)
        os.close(pipe)
        child = self.children[number]
        child[1] -= 1
        if child[1] == 0:
            _, status, usage = os.wait4(child[0], 0)
            self.tell(number, "exit", [os.waitstatus_to_exitcode(status), usage.ru_maxrss * 1024])
            del self.children[number]

    def serve(self):
        waiting = b""
        while True:
            for key, _ in self.selector.select():
                if key.data:
                    self.read(key.fd, *key.data)
                    continue
                data = os.read(0, 65536)
                if not data:
                    return
                *lines, waiting = (waiting + data).split(b"\n")
                for line in lines:
                    number, action, *values = json.loads(line)
                    if action == "start":
                        self.start(number, *values)
                    elif number in self.children:
                        os.kill(self.children[number][0], signal.SIGKILL)


if __name__ == "__main__":
    forker = Forker()
    forker.tell("ready")
    try:
        forker.serve()
    finally:
        for child, _ in forker.children.values():
            os.kill(child, signal.SIGKILL)
