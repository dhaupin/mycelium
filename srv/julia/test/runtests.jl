using Test
using MyceliumSidecar

@testset "EFI typed functions" begin
    result = l2_topk(Dict("query" => [0.0, 0.0], "rows" => [[1.0, 0.0], [0.0, 2.0]], "k" => 2))
    @test result["indices"] == [0, 1]
    @test result["distances"] == [1.0, 4.0]
    @test call_function("echo", Dict("a" => 1))["a"] == 1
    @test_throws ErrorException call_function("eval", Dict())
    @test_throws ErrorException call_function("missing", Dict())
end
