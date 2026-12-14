reset_alu()

print("ALU_READY")

while True:
    try:
        line = input().strip()

        if line == "PING":
            print("PONG")
            continue

        parts = line.split(",")

        if len(parts) != 3:
            print("ERR,Invalid command")
            continue

        cmd = int(parts[0], 0)
        a = int(parts[1], 0)
        b = int(parts[2], 0)

        if cmd not in (
            ADD, ADC, SUB, DIV, AND,
            MUL, OR, XOR, NOT, SHL, SHR
        ):
            print("ERR,Invalid operation")
            continue

        if not (0 <= a <= 0xFFFFFFFF and
                0 <= b <= 0xFFFFFFFF):
            print("ERR,32-bit range exceeded")
            continue

        status, result, auxiliary = calculate(
            cmd, a, b
        )

        print("OK,{},{},{}".format(
            status, result, auxiliary
        ))

    except KeyboardInterrupt:
        break

    except Exception as e:
        print("ERR," + str(e))