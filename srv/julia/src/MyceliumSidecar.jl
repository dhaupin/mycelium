module MyceliumSidecar

using LinearAlgebra

export SRV_CONTRACT_VERSION, call_function, l2_topk, manifest

const SRV_CONTRACT_VERSION = 1
const RESERVED = Set(["eval", "exec", "system", "run", "include", "require"])

function echo(args)
    return Dict(string(key) => value for (key, value) in pairs(args))
end

function l2_topk(args)
    haskey(args, "query") || error("query is required")
    haskey(args, "rows") || error("rows are required")
    query = Float64.(args["query"])
    rows = [Float64.(row) for row in args["rows"]]
    isempty(rows) && error("rows must not be empty")
    all(length(row) == length(query) for row in rows) ||
        error("rows must be N x D and query must be D")
    k = Int(get(args, "k", 5))
    (1 <= k <= length(rows)) || error("k must be between 1 and the row count")
    distances = [sum(abs2, row .- query) for row in rows]
    order = sortperm(distances, alg=Base.Sort.MergeSort)[1:k]
    return Dict(
        "indices" => order .- 1,
        "distances" => distances[order],
    )
end

function manifest()
    return [
        Dict(
            "name" => "echo",
            "description" => "Return the arguments unchanged.",
            "input_schema" => Dict("type" => "object"),
            "output_schema" => Dict("type" => "object"),
        ),
        Dict(
            "name" => "l2_topk",
            "description" => "Return stable top-k squared L2 matches for a query and rows.",
            "input_schema" => Dict(
                "type" => "object",
                "required" => ["query", "rows"],
                "properties" => Dict(
                    "query" => Dict("type" => "array"),
                    "rows" => Dict("type" => "array"),
                    "k" => Dict("type" => "integer", "minimum" => 1),
                ),
            ),
            "output_schema" => Dict(
                "type" => "object",
                "properties" => Dict(
                    "indices" => Dict("type" => "array"),
                    "distances" => Dict("type" => "array"),
                ),
            ),
        ),
    ]
end

function call_function(name, args)
    name in RESERVED && error("function is not callable: $name")
    name == "echo" && return echo(args)
    name == "l2_topk" && return l2_topk(args)
    error("unknown function: $name")
end

end
