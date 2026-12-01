import ws.fabricmod.networksocket.protocol.FrameCodec;
import ws.fabricmod.networksocket.protocol.WireMessage;

import java.io.EOFException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;

/**
 * Standalone cross-language probe: exercises the same pure-Java wire classes the mod uses
 * against the Python test server. Run it after starting tools/tcp_test_server.py:
 *
 *   java -cp build/classes/java/main;build/tmp/probe ProtocolProbe 127.0.0.1 9000 probe
 */
public final class ProtocolProbe {
    public static void main(String[] args) throws Exception {
        if (args.length < 3) {
            System.err.println("usage: ProtocolProbe <host> <port> <name>");
            System.exit(2);
        }
        String host = args[0];
        int port = Integer.parseInt(args[1]);
        String name = args[2];

        try (Socket socket = new Socket()) {
            socket.connect(new InetSocketAddress(host, port), 3000);
            socket.setSoTimeout(3000);
            InputStream in = socket.getInputStream();
            OutputStream out = socket.getOutputStream();

            byte[] request = FrameCodec.encode(WireMessage.request(name, 13).encode());
            // Split the 64-byte frame into two writes to test the server's reassembly.
            out.write(request, 0, 32);
            out.flush();
            Thread.sleep(10);
            out.write(request, 32, 32);
            out.flush();

            WireMessage response = readMessage(in);
            require(response.type() == WireMessage.Type.RESPONSE, "expected response");
            // The server-side business code may rewrite power, so only check the wire range.
            require(response.power() >= 0 && response.power() <= 15,
                    "response power out of range: " + response.power());
            require(response.tick() >= 0, "response tick is negative");

            byte[] keepalive = FrameCodec.encode(WireMessage.keepalive(name).encode());
            out.write(keepalive);
            out.flush();

            WireMessage keepaliveOk = readMessage(in);
            require(keepaliveOk.type() == WireMessage.Type.KEEPALIVE_OK, "expected keepaliveok");

            System.out.println("PASS request+keepalive against " + host + ":" + port);
        }
    }

    private static WireMessage readMessage(InputStream in) throws Exception {
        byte[] frame = new byte[64];
        int offset = 0;
        while (offset < frame.length) {
            int read = in.read(frame, offset, frame.length - offset);
            if (read < 0) {
                throw new EOFException("server closed the connection");
            }
            offset += read;
        }
        return WireMessage.parse(FrameCodec.decode(frame));
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            System.err.println("FAIL: " + message);
            System.exit(1);
        }
    }
}