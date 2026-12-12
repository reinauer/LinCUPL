// Designs for the EDIF reader of xc95fit, synthesized by Yosys.
module xc95fit_edif(input clk, rst, en, input [15:0] a, input [3:0] d,
                    output par, output reg [3:0] q, output [3:0] y, output z);
    assign par = ^a;                          // XOR gates stay XOR gates
    always @(posedge clk or posedge rst)
        if (rst) q <= 0;
        else if (en) q <= q + d;
    assign y = en ? a[3:0] & d : 4'bz;
    assign z = (a[7:4] == d) | (a[11:8] < q);
endmodule
