using HTTP
using JSON3
using MyceliumSidecar

const TOKEN = get(ENV, "MYCELIUM_SRV_TOKEN", "")
const HOST = get(ENV, "MYCELIUM_SRV_HOST", "127.0.0.1")
const PORT = parse(Int, get(ENV, "MYCELIUM_SRV_PORT", "8766"))

function authorized(request)
    isempty(TOKEN) && return true
    supplied = something(HTTP.header(request, "X-Mycelium-Token"), "")
    if isempty(supplied)
        auth = something(HTTP.header(request, "Authorization"), "")
        startswith(auth, "Bearer ") && (supplied = auth[8:end])
    end
    return supplied == TOKEN
end

function json_response(status, payload)
    return HTTP.Response(status, ["Content-Type" => "application/json"], JSON3.write(payload))
end

function handle(request)
    authorized(request) || return json_response(401, Dict("ok" => false, "code" => "unauthorized"))
    if request.method == "GET" && request.target == "/health"
        return json_response(200, Dict(
            "ok" => true,
            "service" => "mycelium-julia-srv",
            "srv_contract" => SRV_CONTRACT_VERSION,
            "functions" => manifest(),
        ))
    end
    if request.method == "POST" && request.target == "/stop"
        @async begin
            sleep(0.1)
            exit(0)
        end
        return json_response(200, Dict("ok" => true))
    end
    if request.method == "POST" && request.target == "/call"
        try
            body = JSON3.read(String(request.body))
            name = String(body[:function])
            raw_args = get(body, :args, nothing)
            args = raw_args === nothing ? Dict{String,Any}() : Dict(string(k) => v for (k, v) in pairs(raw_args))
            result = call_function(name, args)
            return json_response(200, Dict("ok" => true, "function" => name, "result" => result))
        catch error
            return json_response(400, Dict("ok" => false, "code" => "EFI_BAD_ARGUMENT", "error" => string(error)))
        end
    end
    return json_response(404, Dict("ok" => false, "code" => "not_found"))
end

println("mycelium julia srv listening on http://$HOST:$PORT")
HTTP.serve(handle, HOST, PORT)
