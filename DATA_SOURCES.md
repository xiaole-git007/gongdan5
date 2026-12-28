# 教学样本来源与使用说明

本项目演示工业质检流程。图像和声音来自不同设备，组合事件为模拟配对。报告中的预测、标注和复核意见仅供教学及回归测试。原作者及数据提供者未对本项目作出背书。以下说明按素材分别适用，不改变各自的许可条件。

## 铸件图像 D03

Ravirajsinh Dabhi，[Casting product image data for quality inspection](https://www.kaggle.com/datasets/ravirajsinh45/real-life-industrial-dataset-of-casting-product)，Kaggle 版本 1。原始样本适用 [CC BY-NC-ND 4.0](https://creativecommons.org/licenses/by-nc-nd/4.0/)。项目用于非商业教学，样本文件保留原始 JPEG 内容。模型结果另行记录。请勿将素材用于商业用途或分发改编后的素材。

## 水泵录音 D04

Harsh Purohit、Ryo Tanabe、Kenji Ichige、Takashi Endo、Yuki Nikaido、Kaori Suefusa、Yohei Kawaguchi，[MIMII Dataset](https://doi.org/10.5281/zenodo.3384388)，2019，0_dB_pump.zip。录音从八通道源文件提取第一声道，保存为 16 kHz、16 位单声道 WAV。原始录音及本项目提供的提取版均按 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) 共享。音频在 HTML 中以数据形式嵌入，部分页面另附推理结果。

## 外域校验 D05

[MIMII DUE](https://doi.org/10.5281/zenodo.4740355) 用于检查域外录音。项目说明中的命中统计与音频指纹不能证明系统能识别任意新设备。未打包训练数据原始压缩包。

## PCB 和测量参考图

- D01 来自 tangsanli5201 的 [DeepPCB](https://github.com/tangsanli5201/DeepPCB/tree/08e98c4db5922613fb97176eb3d6497d48260cb1)。随附[上游 MIT 许可原文](DeepPCB-LICENSE.txt)。
- 棋盘与卡片尺寸参考来自 [saksunger/object_dimension_measurement](https://github.com/saksunger/object_dimension_measurement/tree/9e3adc7) 的公开测量示例。仅用于说明参考物和误差核验方法。项目未对第三方图像另行授予权利。

## 模型

推理资产版本和用法见 [模型清单](models/README.md)，文件摘要见 [SHA256SUMS](models/SHA256SUMS)。ResNet50 为 TorchVision 的 resnet50-11ad3fa6.pth 权重，PCB 检测模型使用 Ultralytics 训练。再利用前请核对上游模型、训练数据和依赖的适用条款。Ollama 程序和模型需在使用环境中单独安装。
